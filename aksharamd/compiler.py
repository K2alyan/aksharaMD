from __future__ import annotations

import hashlib
import logging
import os
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .assessment.models import TaskProfile
    from .packaging.models import PackageProfile

logger = logging.getLogger(__name__)

# 500 MB default; override with AKSHARAMD_MAX_FILE_BYTES env var
_MAX_FILE_BYTES = int(os.environ.get("AKSHARAMD_MAX_FILE_BYTES", str(500 * 1024 * 1024)))

import filetype
import requests
from requests.adapters import BaseAdapter, HTTPAdapter

from . import ledger as _ledger
from .context import CompilationContext
from .models.manifest import Manifest
from .parser_contract import ParserAdapter

# Import all built-in plugins to trigger registration (side-effect imports)
from .plugins import parsers as _parsers_pkg  # noqa: F401
from .plugins import registry
from .plugins.base import (
    BasePlugin,
    CleanerPlugin,
    ExporterPlugin,
    OptimizerPlugin,
    ParserPlugin,
    ValidatorPlugin,
)
from .plugins.chunkers import semantic as _chunker_pkg  # noqa: F401
from .plugins.cleaners import default as _cleaner_pkg  # noqa: F401
from .plugins.exporters import json_exporter as _json_exporter_pkg  # noqa: F401
from .plugins.exporters import markdown as _md_exporter_pkg  # noqa: F401
from .plugins.exporters import quality_assessment as _quality_assessment_exporter_pkg  # noqa: F401
from .plugins.exporters.markdown import render_markdown
from .plugins.optimizers import token as _optimizer_pkg  # noqa: F401
from .plugins.validators import dropped_content as _dc_validator_pkg  # noqa: F401
from .plugins.validators import encoding_artifacts as _ea_validator_pkg  # noqa: F401
from .plugins.validators import gibberish as _gib_validator_pkg  # noqa: F401
from .plugins.validators import header_footer_table as _hft_validator_pkg  # noqa: F401
from .plugins.validators import multicolumn as _multicolumn_validator_pkg  # noqa: F401
from .plugins.validators import placeholder_stub as _ps_validator_pkg  # noqa: F401
from .plugins.validators import structure as _validator_pkg  # noqa: F401
from .plugins.validators import table_expectation as _te_validator_pkg  # noqa: F401
from .plugins.validators import table_missing as _tm_validator_pkg  # noqa: F401
from .plugins.validators import table_quality as _tq_validator_pkg  # noqa: F401
from .scoring import compute_confidence
from .utils import count_tokens


@dataclass
class CorpusCompilationResult:
    """Summary of a compile_corpus() run.

    chunks            — packed token-budget groups, same format as the old list[dict] return.
    processed         — count of files successfully compiled with non-empty output.
    failed            — files that raised an exception or had compile errors;
                        each entry has keys 'source', 'error', and 'category' = 'failed'.
    skipped_duplicates — count of near-duplicate files skipped by MinHash LSH.
    low_quality       — files that compiled but produced empty text (no usable content);
                        each entry has keys 'source', 'reason', and 'category' = 'low_quality'.
    unsupported       — files whose extension has no registered parser;
                        each entry has keys 'source', 'extension', and 'category' = 'unsupported'.
    """
    chunks: list[dict] = field(default_factory=list)
    processed: int = 0
    failed: list[dict] = field(default_factory=list)
    skipped_duplicates: int = 0
    low_quality: list[dict] = field(default_factory=list)
    unsupported: list[dict] = field(default_factory=list)

    @property
    def total_scanned(self) -> int:
        return (
            self.processed
            + len(self.failed)
            + self.skipped_duplicates
            + len(self.low_quality)
            + len(self.unsupported)
        )

    @property
    def indexed(self) -> int:
        """Docs that made it into at least one corpus chunk."""
        return sum(len(c["documents"]) for c in self.chunks)


def _is_safe_ip(ip_str: str) -> bool:
    """Return True if *ip_str* resolves to a publicly routable address."""
    import ipaddress
    addr = ipaddress.ip_address(ip_str)
    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
    )


class _PinnedIPAdapter(BaseAdapter):
    """Thread-safe requests transport adapter that connects to a pre-validated IP.

    TCP connects to *pinned_ip*.  TLS SNI and certificate verification use the
    original *hostname*.  The Host header is set to *hostname*, not the IP.

    No global state is modified — safe for concurrent use across threads.
    Each send() call creates its own connection pool; there is no shared state
    between adapter instances or between concurrent calls on the same instance.
    """

    def __init__(self, hostname: str, pinned_ip: str) -> None:
        super().__init__()
        self._hostname = hostname
        self._pinned_ip = pinned_ip

    def send(  # type: ignore[override]
        self,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: float | tuple[float, float] | None = None,
        verify: bool | str = True,
        cert: str | tuple[str, str] | None = None,
        proxies: dict[str, str] | None = None,
    ) -> requests.Response:
        import ssl as _ssl
        from urllib.parse import urlparse

        import urllib3

        parsed = urlparse(request.url)

        if parsed.hostname != self._hostname:
            return HTTPAdapter().send(request, stream=stream, timeout=timeout,
                                      verify=verify, cert=cert, proxies=proxies)

        scheme = parsed.scheme
        port = parsed.port or (443 if scheme == "https" else 80)

        path = parsed.path or "/"
        if parsed.query:
            path += f"?{parsed.query}"

        # Ensure the Host header carries the original hostname, not the pinned IP.
        # http.client would otherwise derive Host from the pool's host attribute.
        headers: dict[str, str] = {k: str(v) for k, v in request.headers.items()}
        if "Host" not in headers:
            port_suffix = (
                f":{parsed.port}"
                if parsed.port and parsed.port not in (80, 443)
                else ""
            )
            headers["Host"] = f"{self._hostname}{port_suffix}"

        # Normalise timeout for urllib3
        if isinstance(timeout, (int, float)):
            u3_timeout: urllib3.Timeout | None = urllib3.Timeout(connect=timeout, read=timeout)
        elif isinstance(timeout, tuple) and len(timeout) == 2:
            u3_timeout = urllib3.Timeout(connect=timeout[0], read=timeout[1])
        else:
            u3_timeout = None

        if scheme == "https":
            # Build an SSL context that verifies the cert against the original
            # hostname even though the TCP socket connects to the pinned IP.
            # server_hostname (passed as conn_kw) controls TLS SNI + verification.
            if isinstance(verify, str):
                ssl_ctx = _ssl.create_default_context(cafile=verify)
            elif verify:
                ssl_ctx = _ssl.create_default_context()
            else:
                ssl_ctx = _ssl.create_default_context()
                ssl_ctx.check_hostname = False
                ssl_ctx.verify_mode = _ssl.CERT_NONE

            pool: urllib3.HTTPConnectionPool = urllib3.HTTPSConnectionPool(
                host=self._pinned_ip,
                port=port,
                timeout=u3_timeout,
                ssl_context=ssl_ctx,
                server_hostname=self._hostname,  # SNI + cert-verification hostname
            )
        else:
            pool = urllib3.HTTPConnectionPool(
                host=self._pinned_ip,
                port=port,
                timeout=u3_timeout,
            )

        body = request.body
        urllib3_resp = pool.urlopen(
            method=request.method or "GET",
            url=path,
            headers=headers,
            body=body,  # type: ignore[arg-type]
            preload_content=not stream,
            decode_content=False,
            redirect=False,
        )

        return HTTPAdapter().build_response(request, urllib3_resp)

    def close(self) -> None:
        pass  # per-request pools are not retained; nothing to release


def _fetch_url_to_temp(url: str) -> str:
    """Download *url* to a NamedTemporaryFile; return the temp file path.

    SSRF mitigations applied:
    - Only http/https schemes allowed.
    - All resolved IP addresses (A + AAAA) must be publicly routable.
    - HTTP redirects are disabled; a redirect response is treated as an error.
    - Total download size is capped at _MAX_FILE_BYTES.
    - Validated IP is pinned via _PinnedIPAdapter — no global state modified;
      safe for concurrent use across threads.
    - Partial temp files are deleted on any failure path.
    - Response body is always closed after streaming.
    """
    import mimetypes
    import socket
    import tempfile
    from urllib.parse import urlparse

    import requests

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"URL scheme {parsed.scheme!r} is not allowed; use http or https.")

    hostname = parsed.hostname or ""
    if not hostname:
        raise ValueError("URL is missing a hostname.")

    # Resolve all address families (A + AAAA) and reject any private/loopback result.
    try:
        addr_infos = socket.getaddrinfo(hostname, None)
    except Exception as exc:
        raise ValueError(f"Could not resolve host {hostname!r}: {exc}") from exc

    pinned_ip: str | None = None
    for _family, _type, _proto, _canonname, sockaddr in addr_infos:
        ip_str = str(sockaddr[0])
        if not _is_safe_ip(ip_str):
            raise ValueError(
                f"Requests to private/internal addresses are not allowed "
                f"(host {hostname!r} resolved to {ip_str})."
            )
        if pinned_ip is None:
            pinned_ip = ip_str

    # _PinnedIPAdapter connects to the validated IP directly via a per-request
    # urllib3 pool — no global getaddrinfo override, safe for concurrent fetches.
    assert pinned_ip is not None
    session = requests.Session()
    adapter = _PinnedIPAdapter(hostname=hostname, pinned_ip=pinned_ip)
    session.mount("http://", adapter)
    session.mount("https://", adapter)

    resp: requests.Response | None = None
    try:
        try:
            # allow_redirects=False prevents a redirect to an internal address bypassing
            # the IP check above (e.g., server responds 301 -> http://169.254.169.254/).
            resp = session.get(
                url,
                timeout=30,
                stream=True,
                allow_redirects=False,
                headers={"User-Agent": "AksharaMD/0.1"},
            )
        except Exception as exc:
            raise ValueError(f"Failed to fetch {url!r}: {exc}") from exc

        if resp.is_redirect or resp.is_permanent_redirect or resp.status_code in (301, 302, 303, 307, 308):
            raise ValueError(
                f"URL {url!r} returned a redirect ({resp.status_code}). "
                "Redirects are not followed for security."
            )

        resp.raise_for_status()

        # Reject early if Content-Length exceeds limit
        content_length_hdr = resp.headers.get("Content-Length")
        if content_length_hdr:
            try:
                if int(content_length_hdr) > _MAX_FILE_BYTES:
                    raise ValueError(
                        f"Remote file too large ({int(content_length_hdr):,} bytes > "
                        f"{_MAX_FILE_BYTES:,} byte limit)."
                    )
            except (TypeError, ValueError) as exc:
                if "Remote file too large" in str(exc):
                    raise
                # malformed Content-Length — ignore and enforce via byte counting below

        # Prefer the URL path extension; fall back to Content-Type
        url_ext = Path(urlparse(url).path).suffix
        if url_ext and 2 <= len(url_ext) <= 6:
            ext = url_ext
        else:
            content_type = resp.headers.get("Content-Type", "text/html").split(";")[0].strip()
            ext = mimetypes.guess_extension(content_type) or ".html"
            # mimetypes gives odd results for common types on some platforms
            _CT_EXT_MAP = {
                "text/html": ".html",
                "application/pdf": ".pdf",
                "text/plain": ".txt",
                "application/json": ".json",
                "text/xml": ".xml",
                "text/csv": ".csv",
            }
            ext = _CT_EXT_MAP.get(content_type, ext)

        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=ext)
        tmp_name = tmp.name
        download_ok = False
        try:
            downloaded = 0
            for chunk in resp.iter_content(chunk_size=8192):
                if chunk:
                    downloaded += len(chunk)
                    if downloaded > _MAX_FILE_BYTES:
                        raise ValueError(
                            f"Download exceeded size limit of {_MAX_FILE_BYTES:,} bytes. "
                            "Increase AKSHARAMD_MAX_FILE_BYTES to allow larger files."
                        )
                    tmp.write(chunk)
            download_ok = True
        finally:
            tmp.close()
            if not download_ok:
                Path(tmp_name).unlink(missing_ok=True)
    finally:
        session.close()
        if resp is not None:
            resp.close()

    return tmp_name


def _fetch_s3_to_temp(uri: str) -> str:
    """Download an s3://bucket/key URI to a NamedTemporaryFile; return the temp file path.

    Requires boto3 (pip install aksharamd[cloud]). Credentials are resolved by the
    standard boto3 chain (env vars, ~/.aws/credentials, IAM role, etc.).
    """
    import tempfile
    from urllib.parse import urlparse

    try:
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError
    except ImportError:
        raise ValueError(
            "S3 input requires boto3: pip install aksharamd[cloud]"
        )

    parsed = urlparse(uri)
    bucket = parsed.netloc
    key = parsed.path.lstrip("/")
    if not bucket or not key:
        raise ValueError(f"Invalid S3 URI {uri!r}: expected s3://bucket/key")

    try:
        s3 = boto3.client("s3")
        response = s3.get_object(Bucket=bucket, Key=key)
    except (BotoCoreError, ClientError) as exc:
        raise ValueError(f"Failed to fetch {uri!r}: {exc}") from exc

    suffix = Path(key).suffix or ""
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    tmp_name = tmp.name
    body = response["Body"]
    download_ok = False
    try:
        downloaded = 0
        for chunk in iter(lambda: body.read(8192), b""):
            downloaded += len(chunk)
            if downloaded > _MAX_FILE_BYTES:
                raise ValueError(
                    f"S3 object exceeds size limit of {_MAX_FILE_BYTES:,} bytes. "
                    "Increase AKSHARAMD_MAX_FILE_BYTES to allow larger files."
                )
            tmp.write(chunk)
        download_ok = True
    finally:
        tmp.close()
        body.close()
        if not download_ok:
            Path(tmp_name).unlink(missing_ok=True)
    return tmp_name


def _detect_file_type(path: str) -> str:
    p = Path(path)
    ext = p.suffix.lstrip(".").lower()
    if ext:
        return ext
    kind = filetype.guess(path)
    return kind.extension if kind else "txt"


def _compute_source_id(source: str) -> str:
    """Return a 16-char SHA-256 of the normalized source locator.

    For local paths, uses the resolved POSIX absolute path so the ID is
    stable regardless of how the caller spelled the path.  For remote
    URIs (http/https/s3) uses the URI verbatim.
    """
    if source.startswith(("http://", "https://", "s3://")):
        normalized = source
    else:
        try:
            normalized = Path(source).resolve().as_posix()
        except Exception:
            normalized = source
    return hashlib.sha256(normalized.encode()).hexdigest()[:16]


class Compiler:
    def __init__(
        self,
        output_dir: str = "output",
        chunk_size: int = 512,
        chunk_overlap: int = 0,
        safe_mode: bool = False,
        ocr_backend: str = "tesseract",
        task_profile: TaskProfile | None = None,
        parsers: Mapping[str, type[ParserPlugin] | Callable[[], ParserPlugin]] | None = None,
        parser_configuration_id: str | None = None,
        parser_adapter: ParserAdapter | None = None,
    ) -> None:
        if chunk_size <= 0:
            raise ValueError(f"chunk_size must be positive, got {chunk_size}")
        if chunk_overlap < 0:
            raise ValueError(f"chunk_overlap must be >= 0, got {chunk_overlap}")
        if chunk_overlap >= chunk_size:
            raise ValueError(
                f"chunk_overlap ({chunk_overlap}) must be less than chunk_size ({chunk_size})"
            )
        self.output_dir = output_dir
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap
        self.safe_mode = safe_mode
        self.task_profile = task_profile
        # PR 94c: OCR backend selection. Default preserves current per-page
        # Tesseract path exactly; other values route OCR-required pages
        # through the alternate backend in pdf.py after CLI availability
        # check succeeds.
        self.ocr_backend = ocr_backend
        registered_parsers, registered_plugins = registry.snapshot()
        self._parsers: dict[str, type[ParserPlugin] | Callable[[], ParserPlugin]] = dict(registered_parsers)
        if parsers:
            self._parsers.update({key.lower().lstrip("."): value for key, value in parsers.items()})
        self.parser_configuration_id = parser_configuration_id
        self._parser_adapter = parser_adapter
        self._stage_plugin_classes: dict[type, list[type[BasePlugin]]] = {}
        for plugin_type in (CleanerPlugin, OptimizerPlugin, ValidatorPlugin, ExporterPlugin):
            self._stage_plugin_classes[plugin_type] = sorted(
                [cls for cls in registered_plugins
                 if issubclass(cls, plugin_type) and cls is not plugin_type],
                key=lambda cls: cls.priority,
            )
        self._stage_plugins: dict[type, list] = {}

    def _plugins(self, plugin_type: type) -> list:
        if plugin_type not in self._stage_plugins:
            self._stage_plugins[plugin_type] = [cls() for cls in self._stage_plugin_classes[plugin_type]]
        return self._stage_plugins[plugin_type]

    def _parser(self, file_type: str) -> ParserPlugin | None:
        factory = self._parsers.get(file_type.lower())
        if factory is None:
            return None
        return factory()  # type: ignore[operator]

    _ADAPTER_ACCEPTED_MIME_TYPES: frozenset[str] = frozenset({"text/markdown", "text/plain"})

    def _run_parser_adapter(
        self,
        ctx: CompilationContext,
        source: str,
        file_type: str,
        timed: Callable[[str], _StageTimer],
    ) -> bool:
        """Route parsing through ``self._parser_adapter``.

        Reads the source bytes (reusing ``ctx.capture_id`` as the source hash
        when already computed), builds a ``ParserInput``, invokes the adapter,
        validates the returned ``ParsedArtifact``, and populates ``ctx.document``
        by writing the artifact content to a NamedTemporaryFile that the
        built-in ``MarkdownParser`` consumes. Returns True on success.

        On any validation failure, records a ctx.error with the appropriate
        code and returns False; the caller must treat that as an early return.
        Never raises.
        """
        import mimetypes
        import tempfile

        from .parser_contract import ParsedArtifact, ParserInput
        from .plugins.parsers.markdown import MarkdownParser

        adapter = self._parser_adapter
        assert adapter is not None  # narrowed by caller

        source_path = Path(source)
        # Reuse the size-gate-populated bytes if _run_pipeline already read
        # them (the normal path). Only re-read from disk when the field is
        # empty — e.g. an unusual caller invoking _run_parser_adapter
        # without going through the size gate. Avoids a duplicate ~50 MB
        # read on the common large-PDF case.
        if ctx.raw_source_bytes is not None:
            source_bytes = ctx.raw_source_bytes
        else:
            try:
                source_bytes = source_path.read_bytes()
            except OSError as exc:
                ctx.error("PARSE_FAILED", f"Could not read source bytes: {exc}")
                return False
            ctx.raw_source_bytes = source_bytes

        # capture_id is the SHA-256 of the raw source bytes computed earlier;
        # fall back to a fresh digest if the file-size gate did not populate it.
        source_hash = ctx.capture_id or hashlib.sha256(source_bytes).hexdigest()

        media_type, _ = mimetypes.guess_type(source)
        if not media_type:
            media_type = f"application/x-{file_type or 'unknown'}"

        try:
            adapter_input = ParserInput(
                source_id=(ctx.source_id or source_path.name),
                source_hash=source_hash,
                media_type=media_type,
                data=source_bytes,
            )
        except (TypeError, ValueError) as exc:
            ctx.error("PARSE_FAILED", f"Failed to build ParserInput: {exc}")
            return False

        try:
            with timed("parse"):
                artifact = adapter.parse(adapter_input)
        except Exception as exc:
            ctx.error("PARSE_FAILED", f"Parser adapter raised {type(exc).__name__}: {exc}")
            return False

        if not isinstance(artifact, ParsedArtifact):
            ctx.error(
                "PARSE_FAILED",
                f"Parser adapter returned {type(artifact).__name__}, expected ParsedArtifact",
            )
            return False

        # Validate in fail-fast order: hash → id → mime → content_hash.
        if artifact.source_hash != adapter_input.source_hash:
            ctx.error(
                "ADAPTER_SOURCE_HASH_MISMATCH",
                "Parser adapter returned a source_hash that does not match the compiler input.",
                metadata={"expected": adapter_input.source_hash, "got": artifact.source_hash},
            )
            return False

        if artifact.source_id != adapter_input.source_id:
            ctx.error(
                "ADAPTER_SOURCE_ID_MISMATCH",
                "Parser adapter returned a source_id that does not match the compiler input.",
                metadata={"expected": adapter_input.source_id, "got": artifact.source_id},
            )
            return False

        mime = artifact.content_mime_type.split(";", 1)[0].strip().lower()
        if mime not in self._ADAPTER_ACCEPTED_MIME_TYPES:
            ctx.error(
                "ADAPTER_UNSUPPORTED_MEDIA_TYPE",
                f"Parser adapter returned unsupported content_mime_type {mime!r}; "
                f"only {sorted(self._ADAPTER_ACCEPTED_MIME_TYPES)} accepted in this release.",
                metadata={"media_type": artifact.content_mime_type},
            )
            return False

        expected_content_hash = hashlib.sha256(artifact.content).hexdigest()
        if artifact.content_hash != expected_content_hash:
            ctx.error(
                "ADAPTER_CONTENT_HASH_MISMATCH",
                "Parser adapter returned a content_hash that does not match its content bytes.",
                metadata={"expected": expected_content_hash, "got": artifact.content_hash},
            )
            return False

        # Thread provenance into ctx BEFORE running the temp parser so downstream
        # exporters observe the external adapter's identity, not the built-in
        # MarkdownParser's.
        ctx.parser_name = artifact.parser_name
        ctx.parser_version = artifact.parser_version
        ctx.parser_configuration_id = artifact.parser_configuration_id

        original_source = ctx.source
        tmp_path: str | None = None
        try:
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".md")
            tmp_path = tmp.name
            try:
                tmp.write(artifact.content)
            finally:
                tmp.close()
            ctx.source = tmp_path
            try:
                ctx = MarkdownParser().execute(ctx)
            except Exception as exc:
                ctx.error("PARSE_FAILED", f"Downstream markdown ingestion failed: {exc}")
                return False
        finally:
            ctx.source = original_source
            if tmp_path is not None:
                try:
                    Path(tmp_path).unlink(missing_ok=True)
                except OSError as unlink_exc:
                    logger.debug("Failed to delete adapter temp file %s: %s", tmp_path, unlink_exc)

        if ctx.document is None:
            if not ctx.validation.errors:
                ctx.error("PARSE_FAILED", "Adapter produced no document")
            return False

        if artifact.declared_truncated:
            metadata = dict(ctx.document.metadata or {})
            metadata["declared_truncated"] = True
            ctx.document = ctx.document.model_copy(update={"metadata": metadata})

        return True

    # ── Public API ─────────────────────────────────────────────────────────────

    def stream(self, source: str, on_stage: Callable[[str], None] | None = None) -> Iterator:
        """Stream blocks from a document as they become available.

        Runs detect → parse → clean → optimize, then yields each Block one at
        a time.  The validate, chunk, manifest, and export stages are skipped,
        so there is no manifest or disk output.  Use compile() when you need
        those.

        Blocks are already cleaned and optimized when yielded.  Callers
        should still apply readiness checks, chunking policy, source/citation
        metadata, and retrieval evaluation before embedding into a vector store
        or RAG pipeline.  For streaming MCP responses, blocks can be forwarded
        as they arrive.

        Example::

            for block in compiler.stream("report.pdf"):
                if block.type == BlockType.TABLE:
                    index_table(block)
                else:
                    embed(block.content)
        """
        from .models.block import Block as _Block  # noqa: F401 — used in type annotation

        ctx, _, _ = self._run_pipeline(source, on_stage=on_stage)
        if ctx.document:
            yield from ctx.document.blocks

    def compile(self, source: str, on_stage: Callable[[str], None] | None = None, source_id: str | None = None) -> CompilationContext:
        """Full compilation: parse → optimise → export to disk. Returns context."""
        ctx, stage_timings, t0 = self._run_pipeline(source, on_stage=on_stage, source_id=source_id)

        if on_stage:
            on_stage("Writing output files")
        with _StageTimer(stage_timings, "export"):
            for plugin in self._plugins(ExporterPlugin):
                ctx = plugin.execute(ctx)

        return self._finalise(ctx, stage_timings, t0)

    def compile_with_baselines(
        self,
        source: str,
        on_stage: Callable[[str], None] | None = None,
        source_id: str | None = None,
    ) -> tuple[CompilationContext, list]:
        """Like compile(), but captures the pre-optimization block list.

        Returns (ctx, pre_opt_blocks) where pre_opt_blocks contains the
        document blocks BEFORE the optimizer runs (with repeated headers,
        footers, and other furniture still present).
        """
        pre_opt_capture: list = []
        ctx, stage_timings, t0 = self._run_pipeline(
            source, on_stage=on_stage, source_id=source_id,
            _pre_optimize_capture=pre_opt_capture,
        )
        if on_stage:
            on_stage("Writing output files")
        with _StageTimer(stage_timings, "export"):
            for plugin in self._plugins(ExporterPlugin):
                ctx = plugin.execute(ctx)

        pre_opt_blocks = pre_opt_capture[0] if pre_opt_capture else []
        return self._finalise(ctx, stage_timings, t0), pre_opt_blocks

    def compile_to_multimodal(self, source: str, on_stage: Callable[[str], None] | None = None, source_id: str | None = None) -> tuple[list[dict], CompilationContext]:
        """Compile to an interleaved text+image content array for multimodal LLMs.

        Returns (content_array, ctx) where content_array is a list of Anthropic-compatible
        content dicts: {"type": "text", "text": ...} and {"type": "image", "source": {...}}.
        Images appear inline at their document position — Figure 4 is right there between the
        paragraphs that reference it, not appended at the end.
        """
        from .plugins.exporters.multimodal import build_multimodal_content

        ctx, stage_timings, t0 = self._run_pipeline(source, on_stage=on_stage, source_id=source_id)

        if ctx.document:
            content = build_multimodal_content(ctx.document)
        else:
            content = [{"type": "text", "text": ""}]

        return content, self._finalise(ctx, stage_timings, t0)

    def compile_to_string(self, source: str, on_stage: Callable[[str], None] | None = None, source_id: str | None = None) -> tuple[str, CompilationContext]:
        """Compile to a markdown string without writing any files to disk.

        Ideal for MCP server and programmatic usage where disk I/O is unwanted.
        Returns (markdown_text, ctx) — ctx.manifest has the full stats.
        """
        from .plugins.exporters.markdown import _block_to_md

        ctx, stage_timings, t0 = self._run_pipeline(source, on_stage=on_stage, source_id=source_id)

        if ctx.document:
            lines = [_block_to_md(b) for b in ctx.document.blocks]
            text = "\n\n".join(ln for ln in lines if ln)
        else:
            text = ""

        return text, self._finalise(ctx, stage_timings, t0)

    def compile_package(
        self,
        source: str,
        profile: PackageProfile | None = None,
        on_stage: Callable[[str], None] | None = None,
        source_id: str | None = None,
    ) -> CompilationContext:
        """Full compilation + package artifact generation.

        Like compile(), but additionally writes:
          tables/<block_id>.json  — structured table artifacts
          images/<asset_id>.png   — embedded images with bytes
          regions/<id>.png        — page-region or full-page fallbacks (when fitz available)
          package_plan.json       — planner decisions per element
          token_report.json       — token accounting

        All existing outputs (document.json, document.md, manifest.json,
        validation.json, chunks/) are produced identically to compile().
        Packaging decisions do not affect document_id, block IDs, or chunk IDs.
        """
        from .packaging import PackageProfile as _PackageProfile
        from .packaging import PackageWriter, build_token_report, plan_document

        if profile is None:
            profile = _PackageProfile()

        # Run standard pipeline + standard exporters (identical to compile())
        ctx, stage_timings, t0 = self._run_pipeline(source, on_stage=on_stage, source_id=source_id)

        if on_stage:
            on_stage("Writing output files")
        with _StageTimer(stage_timings, "export"):
            for plugin in self._plugins(ExporterPlugin):
                ctx = plugin.execute(ctx)

        if ctx.document is None:
            return self._finalise(ctx, stage_timings, t0)

        # Package planning
        if on_stage:
            on_stage("Planning package elements")
        pkg_plan = plan_document(ctx.document, profile, ctx.validation)

        # Package writing
        if on_stage:
            on_stage("Writing package artifacts")
        writer = PackageWriter()
        asset_refs, fidelity = writer.write(
            ctx.output_dir, pkg_plan, ctx.document, ctx.validation
        )

        # Token report
        raw_tokens = ctx.manifest.original_tokens if ctx.manifest else 0
        opt_tokens = ctx.manifest.optimized_tokens if ctx.manifest else 0
        token_report = build_token_report(
            pkg_plan.document_id, pkg_plan, raw_tokens, opt_tokens, asset_refs
        )
        from pathlib import Path as _Path
        (_Path(ctx.output_dir) / "token_report.json").write_text(
            token_report.model_dump_json(indent=2), encoding="utf-8"
        )

        # LLM payload
        try:
            from .packaging.payload_builder import build_llm_payload as _build_payload
            payload = _build_payload(
                pkg_plan, ctx.document, _Path(ctx.output_dir), asset_refs, profile
            )
            (_Path(ctx.output_dir) / "llm_payload.json").write_text(
                payload.model_dump_json(indent=2), encoding="utf-8"
            )
            ctx.package_payload = payload
        except Exception as _payload_exc:
            logger.warning("LLM payload generation failed (non-fatal): %s", _payload_exc)

        # Fidelity report goes into validation.json as an additive key
        import json as _json
        validation_path = _Path(ctx.output_dir) / "validation.json"
        if validation_path.exists():
            try:
                val_data = _json.loads(validation_path.read_text(encoding="utf-8"))
                val_data["package_fidelity"] = _json.loads(fidelity.model_dump_json())
                validation_path.write_text(
                    _json.dumps(val_data, indent=2, ensure_ascii=False), encoding="utf-8"
                )
            except Exception:
                pass  # non-fatal

        # Update manifest with package fields
        if ctx.manifest:
            ctx.manifest = ctx.manifest.model_copy(update={
                "package_mode": str(profile.mode),
                "planner_version": pkg_plan.planner_version,
            })
            from pathlib import Path as _Path2
            (_Path2(ctx.output_dir) / "manifest.json").write_text(
                ctx.manifest.model_dump_json(indent=2), encoding="utf-8"
            )

        ctx.package_plan = pkg_plan
        ctx.package_assets = asset_refs

        return self._finalise(ctx, stage_timings, t0)

    def compile_corpus(
        self,
        source_dir: str,
        token_budget: int = 60_000,
        glob: str = "**/*",
        dedup_threshold: float = 0.5,
        max_bisect_depth: int = 3,
        on_file: Callable[[str, int, int], None] | None = None,
    ) -> CorpusCompilationResult:
        """Compile every supported file under *source_dir* and pack the results into
        token-budget-aware groups ready for downstream LLM processing (e.g. Graphify).

        Files are grouped by their immediate parent directory first (keeping related
        artefacts together), then packed greedily into chunks up to *token_budget*.
        If a single document exceeds the budget it is placed alone.  Groups that
        exceed the budget are bisected recursively (up to *max_bisect_depth* times).

        Near-duplicate documents (Jaccard ≥ *dedup_threshold* across the whole
        corpus) are skipped automatically via MinHash LSH.

        Returns a CorpusCompilationResult. The .chunks attribute contains the packed
        chunk dicts (same schema as before). .failed lists every file that errored
        so callers know exactly what was dropped.
        """
        from .dedup.minhash import CorpusDeduplicator
        source_path = Path(source_dir).resolve()
        supported_exts = {f".{e}" for e in self._parsers}

        dedup = CorpusDeduplicator(threshold=dedup_threshold)
        result = CorpusCompilationResult()
        chunks: list[dict] = []

        # ── Scan all files, split supported vs unsupported ────────────────────
        all_files = sorted(
            (p for p in source_path.glob(glob) if p.is_file()),
            key=lambda p: (p.parent, p.name),
        )
        files = [p for p in all_files if p.suffix.lower() in supported_exts]
        for p in all_files:
            if p.suffix.lower() not in supported_exts:
                rel_unsup = str(p.relative_to(source_path))
                result.unsupported.append({
                    "source": rel_unsup,
                    "extension": p.suffix.lower() or "(none)",
                    "category": "unsupported",
                })

        total_files = len(files)
        compiled: list[dict] = []
        for idx, file_path in enumerate(files):
            if on_file:
                on_file(file_path.name, idx, total_files)
            rel = str(file_path.relative_to(source_path))
            try:
                text, ctx = self.compile_to_string(str(file_path))
            except Exception as exc:
                logger.debug("Corpus: failed to compile %s", file_path, exc_info=True)
                result.failed.append({"source": rel, "error": str(exc)})
                continue

            # Compilation errors stored in context (not raised as exceptions)
            if ctx.validation.errors:
                err_msg = "; ".join(e.message for e in ctx.validation.errors)
                logger.debug("Corpus: compile errors in %s: %s", file_path, err_msg)
                result.failed.append({"source": rel, "error": err_msg})
                continue

            if not text.strip():
                logger.debug("Corpus: empty output for %s", file_path)
                result.low_quality.append({
                    "source": rel,
                    "reason": "empty output after compilation",
                    "category": "low_quality",
                })
                continue

            dupes = dedup.add(rel, text)
            if dupes:
                logger.debug("Corpus: skipping near-duplicate %s (matches %s)", rel, dupes[0])
                result.skipped_duplicates += 1
                continue

            m = ctx.manifest
            doc_entry = {
                "source": rel,
                "file_type": m.file_type if m else file_path.suffix.lstrip("."),
                "tokens": m.optimized_tokens if m else count_tokens(text),
                "confidence": {
                    "extracted": m.blocks_extracted if m else 0,
                    "inferred":  m.blocks_inferred  if m else 0,
                    "ambiguous": m.blocks_ambiguous  if m else 0,
                },
                "text": text,
            }
            compiled.append(doc_entry)
            result.processed += 1

        # ── Pack into token-budget chunks by directory ─────────────────────────
        def _pack(docs: list[dict], depth: int) -> list[dict]:
            """Greedily pack docs into chunks ≤ token_budget; bisect if oversized."""
            packed: list[dict] = []
            current: list[dict] = []
            current_tokens = 0

            def flush() -> None:
                if current:
                    packed.append({
                        "chunk_index": len(chunks) + len(packed),
                        "token_count": sum(d["tokens"] for d in current),
                        "documents": list(current),
                    })

            for doc in docs:
                t = doc["tokens"]
                if current and current_tokens + t > token_budget:
                    if depth < max_bisect_depth and current_tokens > token_budget:
                        mid = len(current) // 2
                        packed.extend(_pack(current[:mid], depth + 1))
                        packed.extend(_pack(current[mid:], depth + 1))
                        current.clear()
                        current_tokens = 0
                    else:
                        flush()
                        current.clear()
                        current_tokens = 0
                current.append(doc)
                current_tokens += t
            flush()
            return packed

        # Group by immediate parent directory
        from itertools import groupby
        compiled.sort(key=lambda d: str(Path(d["source"]).parent))
        for _dir, group in groupby(compiled, key=lambda d: str(Path(d["source"]).parent)):
            chunks.extend(_pack(list(group), 0))

        # Re-index chunks sequentially
        for i, chunk in enumerate(chunks):
            chunk["chunk_index"] = i

        result.chunks = chunks
        return result

    # ── Internal pipeline ──────────────────────────────────────────────────────

    def _run_pipeline(
        self,
        source: str,
        on_stage: Callable[[str], None] | None = None,
        source_id: str | None = None,
        _pre_optimize_capture: list | None = None,
    ) -> tuple[CompilationContext, dict[str, float], float]:
        """Stages 1-9: detect → parse → clean → optimise → validate → chunk →
        tokenise → manifest → readiness score.  Does NOT write to disk."""
        t0 = time.perf_counter()
        stage_timings: dict[str, float] = {}

        # Resolve URL sources before creating context
        _original_source = source
        _temp_path: str | None = None
        if source.startswith(("http://", "https://")):
            if self.safe_mode:
                ctx = CompilationContext(source=source, output_dir=self.output_dir, safe_mode=True)
                ctx.error("SAFE_MODE_BLOCKED", "URL fetching is disabled in safe mode.")
                return ctx, stage_timings, t0
            try:
                source = _fetch_url_to_temp(source)
                _temp_path = source
            except ValueError as exc:
                ctx = CompilationContext(source=_original_source, output_dir=self.output_dir)
                ctx.error("URL_FETCH_ERROR", str(exc))
                return ctx, stage_timings, t0
        elif source.startswith("s3://"):
            if self.safe_mode:
                ctx = CompilationContext(source=source, output_dir=self.output_dir, safe_mode=True)
                ctx.error("SAFE_MODE_BLOCKED", "S3 fetching is disabled in safe mode.")
                return ctx, stage_timings, t0
            try:
                source = _fetch_s3_to_temp(source)
                _temp_path = source
            except ValueError as exc:
                ctx = CompilationContext(source=_original_source, output_dir=self.output_dir)
                ctx.error("URL_FETCH_ERROR", str(exc))
                return ctx, stage_timings, t0
        elif "://" in source:
            ctx = CompilationContext(source=source, output_dir=self.output_dir)
            ctx.error("URL_FETCH_ERROR", f"Unsupported URL scheme in {source!r}. Only http, https, and s3 are supported.")
            return ctx, stage_timings, t0

        try:
            ctx = CompilationContext(
                source=source,
                output_dir=self.output_dir,
                safe_mode=self.safe_mode,
                ocr_backend=self.ocr_backend,
                task_profile=self.task_profile,
            )
            ctx.remote_source = _temp_path is not None
            ctx.progress = on_stage  # parsers can call ctx.progress() for fine-grained events

            def timed(name: str) -> _StageTimer:
                return _StageTimer(stage_timings, name)

            # 0. File size gate — reject before any I/O-heavy parsing
            _file_modified_at: str | None = None
            try:
                _stat = Path(source).stat()
                file_size = _stat.st_size
                _file_modified_at = datetime.fromtimestamp(_stat.st_mtime, tz=UTC).isoformat()
                if file_size > _MAX_FILE_BYTES:
                    ctx.error(
                        "FILE_TOO_LARGE",
                        f"File is {file_size:,} bytes; limit is {_MAX_FILE_BYTES:,} bytes. "
                        f"Set AKSHARAMD_MAX_FILE_BYTES to raise the limit.",
                    )
                    return ctx, stage_timings, t0
                # Read once, use twice: hash for capture_id, mirror onto ctx
                # so substance detectors can compare parsed output vs source.
                _source_bytes = Path(source).read_bytes()
                ctx.capture_id = hashlib.sha256(_source_bytes).hexdigest()
                ctx.raw_source_bytes = _source_bytes
            except OSError:
                pass  # missing file handled by parser with a clearer message

            # 1. Detect
            if on_stage:
                on_stage("Detecting file type")
            file_type = _detect_file_type(source)

            # 2. Parse
            if self._parser_adapter is not None:
                if on_stage:
                    on_stage(f"Parsing {file_type.upper()} via external adapter")
                # Mark the context so PDF-geometry detectors can skip cleanly
                # even if a downstream caller manually forces the Document's
                # file_type back to a PDF-family value.
                ctx.parser_provided_via_adapter = True
                if not self._run_parser_adapter(ctx, source, file_type, timed):
                    return ctx, stage_timings, t0
            else:
                parser = self._parser(file_type)
                if parser is None:
                    ctx.error("NO_PARSER", f"No parser registered for file type: {file_type}")
                    return ctx, stage_timings, t0
                ctx.parser_name = parser.name
                ctx.parser_configuration_id = self.parser_configuration_id
                if on_stage:
                    on_stage(f"Parsing {file_type.upper()} document")
                with timed("parse"):
                    ctx = parser.execute(ctx)
                if ctx.document is None:
                    # Don't add a redundant PARSE_FAILED when the parser already
                    # set a specific error explaining why (e.g., ENCRYPTED_PDF).
                    if not ctx.validation.errors:
                        ctx.error("PARSE_FAILED", "Parser produced no document")
                    return ctx, stage_timings, t0
            assert ctx.document is not None  # both branches guarantee this
            # In the parser_adapter branch the Document was built from the
            # adapter's markdown output by the built-in MarkdownParser, which
            # already set file_type="md". Preserving that is essential: PDF-only
            # readiness detectors (MISSING_PAGE, W_MULTICOLUMN_ORDER, etc.)
            # rely on PDF block/page geometry that markdown-derived Documents
            # do not carry, and would fire false positives if we forced
            # file_type back to the source-detected value.
            effective_file_type = "md" if self._parser_adapter is not None else file_type
            ctx.document = ctx.document.model_copy(update={"file_type": effective_file_type})

            # 3. Clean
            if on_stage:
                pages = ctx.document.pages if ctx.document else 0
                page_info = f" ({pages} pages)" if pages > 0 else ""
                on_stage(f"Cleaning blocks{page_info}")
            with timed("clean"):
                for plugin in self._plugins(CleanerPlugin):
                    ctx = plugin.execute(ctx)

            # Capture pre-optimization blocks for Baseline A
            if _pre_optimize_capture is not None and ctx.document is not None:
                _pre_optimize_capture.append(list(ctx.document.blocks))

            # 3.5 Key-value group promotion (post-parse, pre-optimize)
            if on_stage:
                on_stage("Promoting key-value structures")
            with timed("transform_kv"):
                from .plugins.transformers.key_value_promoter import detect_and_promote_key_value_groups
                ctx = detect_and_promote_key_value_groups(ctx)

            # 4. Optimise
            if on_stage:
                on_stage("Optimizing tokens")
            with timed("optimize"):
                for plugin in self._plugins(OptimizerPlugin):
                    ctx = plugin.execute(ctx)

            # 5. Validate
            if on_stage:
                on_stage("Validating structure")
            with timed("validate"):
                for plugin in self._plugins(ValidatorPlugin):
                    ctx = plugin.execute(ctx)

            # Compute document_id from final block state before chunking so chunk
            # IDs can reference it.  Must happen after all cleaners/optimizers run.
            if ctx.document:
                ctx.document.compute_id()

            # 6. Chunk
            if on_stage:
                on_stage("Chunking for context windows")
            with timed("chunk"):
                # SemanticChunker is instantiated directly rather than via the plugin
                # registry because the registry caches no-arg instances and cannot
                # propagate per-compilation parameters (chunk_size, chunk_overlap).
                # This is intentional minimal-scope behaviour for the first pass.
                # Revisit when --chunk-strategy is added and a registry-level
                # configuration mechanism is designed.
                from .plugins.chunkers.semantic import SemanticChunker as _SemanticChunker
                ctx = _SemanticChunker(
                    max_tokens=self._chunk_size,
                    overlap_tokens=self._chunk_overlap,
                ).execute(ctx)

            # 7. Count tokens
            if on_stage:
                on_stage("Counting tokens")
            with timed("tokenize"):
                if ctx.document:
                    optimized_text = render_markdown(ctx.document)
                    optimized_tokens = count_tokens(optimized_text)
                else:
                    optimized_tokens = 0

            original_tokens = ctx.original_tokens or optimized_tokens
            reduction = (
                round((1 - optimized_tokens / original_tokens) * 100, 2)
                if original_tokens > 0 else 0.0
            )

            # 8. Package manifest
            from .models.block import ExtractionConfidence
            doc = ctx.document
            images = sum(1 for b in doc.blocks if b.type.value == "image") if doc else 0
            tables = sum(1 for b in doc.blocks if b.type.value == "table") if doc else 0
            blocks_extracted = sum(1 for b in doc.blocks if b.confidence == ExtractionConfidence.EXTRACTED) if doc else 0
            blocks_inferred  = sum(1 for b in doc.blocks if b.confidence == ExtractionConfidence.INFERRED)  if doc else 0
            blocks_ambiguous = sum(1 for b in doc.blocks if b.confidence == ExtractionConfidence.AMBIGUOUS) if doc else 0

            pdf_meta = doc.metadata if doc else {}
            pdf_classification = pdf_meta.get("pdf_classification", "")
            ocr_available = pdf_meta.get("pdf_ocr_available")
            image_pages = pdf_meta.get("pdf_stats", {}).get("image_pages", 0) if pdf_meta else 0
            vision_available = pdf_meta.get("pdf_vision_available")
            vision_pages = pdf_meta.get("pdf_vision_pages", 0)

            # PR 100: OCR backend telemetry. Always record which backend the
            # user requested and which one actually ran. For "auto", also
            # record the structured Auto Policy v1 decision + policy version.
            _ocr_requested = self.ocr_backend
            _auto_decision = getattr(ctx, "ocr_auto_decision", None)
            if _auto_decision is not None:
                _ocr_selected = _auto_decision.selected_backend
                _ocr_auto_policy_version = _auto_decision.policy_version
                _ocr_auto_decision_payload: dict | None = {
                    "total_pages": _auto_decision.total_pages,
                    "ocr_required_pages": _auto_decision.ocr_required_pages,
                    "ocr_required_fraction": _auto_decision.ocr_required_fraction,
                    "minimum_pages_threshold": _auto_decision.minimum_pages_threshold,
                    "fraction_threshold": _auto_decision.fraction_threshold,
                    "preferred_backend": _auto_decision.preferred_backend,
                    "preferred_backend_runnable": _auto_decision.preferred_backend_runnable,
                    "fallback_occurred": _auto_decision.fallback_occurred,
                    "fallback_reason": _auto_decision.fallback_reason,
                    "recommended_command": _auto_decision.recommended_command,
                }
            else:
                # Explicit request — the selected backend equals the request.
                # For a digital-only PDF with no OCR needed, this still
                # records what would have been used, per PR 100 spec.
                _ocr_selected = _ocr_requested
                _ocr_auto_policy_version = None
                _ocr_auto_decision_payload = None

            # Output Safety Policy v1 audit propagation: when the auto
            # fallback fired, ``ctx.ocr_output_safety_audit`` carries a
            # bounded per-page evidence payload. When it did not fire,
            # every field below stays None so the manifest schema is
            # backwards-transparent.
            _safety_audit = getattr(ctx, "ocr_output_safety_audit", None) or {}
            _safety_policy_version = _safety_audit.get("output_safety_policy_version")
            _safety_initially = _safety_audit.get("initially_selected_backend")
            _safety_final = _safety_audit.get("final_backend")
            _safety_discarded = _safety_audit.get("discarded_backend")
            _safety_reason = _safety_audit.get("fallback_reason")
            _safety_affected = _safety_audit.get("affected_page_count")
            _safety_signals = _safety_audit.get("repetition_signals")
            # Historical ``ocr_backend_selected`` semantics: the FINAL
            # effective backend that produced output. On fallback, this
            # becomes "tesseract" so legacy readers still see the right
            # runtime backend.
            if _safety_final is not None:
                _ocr_selected = _safety_final

            ctx.manifest = Manifest(
                source=source,
                file_type=file_type,
                pages=doc.pages if doc else 0,
                chunks=len(ctx.chunks),
                chunk_size=self._chunk_size,
                chunk_overlap=self._chunk_overlap,
                images=images,
                tables=tables,
                original_tokens=original_tokens,
                optimized_tokens=optimized_tokens,
                token_reduction_percent=reduction,
                duplicate_blocks_removed=ctx.duplicate_blocks_removed,
                headers_removed=ctx.headers_removed,
                footers_removed=ctx.footers_removed,
                blocks_extracted=blocks_extracted,
                blocks_inferred=blocks_inferred,
                blocks_ambiguous=blocks_ambiguous,
                elapsed_seconds=round(time.perf_counter() - t0, 3),
                stage_timings=stage_timings,
                pdf_classification=pdf_classification,
                ocr_available=ocr_available,
                image_pages=image_pages,
                vision_available=vision_available,
                vision_pages=vision_pages,
                file_modified_at=_file_modified_at,
                warnings=[i.message for i in ctx.validation.warnings],
                warning_codes=[i.code for i in ctx.validation.warnings],
                errors=[i.message for i in ctx.validation.errors],
                ocr_backend_requested=_ocr_requested,
                ocr_backend_selected=_ocr_selected,
                ocr_auto_policy_version=_ocr_auto_policy_version,
                ocr_auto_decision=_ocr_auto_decision_payload,
                ocr_output_safety_policy_version=_safety_policy_version,
                ocr_initially_selected_backend=_safety_initially,
                ocr_final_backend=_safety_final,
                ocr_discarded_backend=_safety_discarded,
                ocr_fallback_reason=_safety_reason,
                ocr_affected_page_count=_safety_affected,
                ocr_repetition_signals=_safety_signals,
            )

            # 8.5 Source-grounded table geometry check (PDF only).
            # Calls assess_source_candidate() to find tables in the PDF layout
            # layer that are absent or mismatched in the extracted markdown.
            # Writes W_TABLE_GEOMETRY_LOSS so compute_confidence() can cap the
            # score. Wrapped in try/except — a failed assessment never blocks
            # the compile; logged at DEBUG for auditability.
            if (
                ctx.document is not None
                and ctx.document.file_type == "pdf"
                and not getattr(ctx, "parser_provided_via_adapter", False)
            ):
                _sc_pdf_bytes = ctx.raw_bytes()
                if _sc_pdf_bytes is not None and ctx.capture_id:
                    try:
                        from .assessment import (
                            CandidateArtifact,
                            DetectorStatus,
                            SourceArtifact,
                            Verdict,
                            assess_source_candidate,
                        )
                        _sc_md = "\n\n".join(
                            b.content for b in ctx.document.blocks if b.content
                        ).encode("utf-8")
                        _sc_source = SourceArtifact(
                            content_hash=ctx.capture_id,
                            byte_size=len(_sc_pdf_bytes),
                            media_type="application/pdf",
                            logical_id=ctx.source or "source",
                            data=_sc_pdf_bytes,
                        )
                        _sc_candidate = CandidateArtifact(
                            content_hash=hashlib.sha256(_sc_md).hexdigest(),
                            byte_size=len(_sc_md),
                            media_type="text/markdown",
                            logical_id=ctx.source or "candidate",
                            data=_sc_md,
                            original_source_hash=ctx.capture_id,
                        )
                        _sc_assessment = assess_source_candidate(
                            source=_sc_source, candidate=_sc_candidate,
                        )
                        _tbl_det = next(
                            (
                                d for d in _sc_assessment.source_comparison.detectors
                                if d.detector_id == "source.pdf_table_structure_retention"
                            ),
                            None,
                        )
                        if (
                            _tbl_det is not None
                            and _tbl_det.status == DetectorStatus.ACTIVATED
                            and _tbl_det.verdict in (Verdict.FAIL, Verdict.CONCERN)
                        ):
                            _tbl_ev = _tbl_det.raw_evidence or {}
                            ctx.document.metadata["table_geometry_diagnostics"] = {
                                "source_table_count": _tbl_ev.get("source_table_count", 0),
                                "matched_source_table_count": _tbl_ev.get("matched_source_table_count", 0),
                                "candidate_markdown_table_count": _tbl_ev.get("candidate_markdown_table_count", 0),
                                "verdict": str(_tbl_det.verdict),
                                "finding_codes": list(_tbl_det.finding_codes or []),
                                "warning_maturity": "candidate",
                            }
                            _tgl_src = _tbl_ev.get("source_table_count", 0)
                            _tgl_matched = _tbl_ev.get("matched_source_table_count", 0)
                            ctx.warn(
                                "W_TABLE_GEOMETRY_LOSS",
                                (
                                    f"PDF contains {_tgl_src} detected table(s) but only "
                                    f"{_tgl_matched} matched in the extracted markdown — "
                                    f"geometric structure loss detected."
                                ),
                            )
                    except Exception:
                        logger.debug(
                            "Source-candidate table geometry check failed", exc_info=True,
                        )

            # 9. Extraction Confidence Score
            from .models.manifest import _quality_band
            confidence = compute_confidence(ctx)
            ctx.manifest = ctx.manifest.model_copy(update={
                "readiness_score": confidence.score,
                "severity_cap": confidence.severity_cap,
                "quality_band": _quality_band(confidence.score),
                "confidence_notes": confidence.notes,
                "deductions": [d.to_dict() for d in confidence.deductions],
                "informational": [d.to_dict() for d in confidence.informational],
                "scoring_policy_version": confidence.scoring_policy_version,
            })

            # Propagate stable identity to document, manifest, and all chunks.
            # Caller-provided source_id takes precedence; otherwise derive from _original_source
            # so URL/S3 IDs are stable and local paths are resolved to absolute POSIX form.
            _source_id = source_id if source_id is not None else _compute_source_id(_original_source)
            ctx.source_id = _source_id
            _doc_id = ctx.document.document_id if ctx.document else ""
            if ctx.document:
                ctx.document = ctx.document.model_copy(update={
                    "source_id": _source_id,
                    "capture_id": ctx.capture_id,
                })
            if ctx.manifest:
                ctx.manifest = ctx.manifest.model_copy(update={
                    "source_id": _source_id,
                    "capture_id": ctx.capture_id,
                    "document_id": _doc_id,
                })
            for chunk in ctx.chunks:
                chunk.source_id = _source_id
                chunk.capture_id = ctx.capture_id
                chunk.document_id = _doc_id

            # Restore original URL/S3 URI as the canonical source string
            if _temp_path is not None:
                if ctx.document:
                    ctx.document = ctx.document.model_copy(update={"source": _original_source})
                if ctx.manifest:
                    ctx.manifest = ctx.manifest.model_copy(update={"source": _original_source})

            return ctx, stage_timings, t0

        finally:
            if _temp_path is not None:
                try:
                    Path(_temp_path).unlink(missing_ok=True)
                except OSError as exc:
                    logger.debug("Failed to delete temp file %s: %s", _temp_path, exc)

    def _finalise(
        self,
        ctx: CompilationContext,
        stage_timings: dict[str, float],
        t0: float,
    ) -> CompilationContext:
        """Stamp final elapsed time and write ledger entry."""
        final_elapsed = round(time.perf_counter() - t0, 3)
        if ctx.manifest:
            ctx.manifest = ctx.manifest.model_copy(update={
                "elapsed_seconds": final_elapsed,
                "stage_timings": stage_timings,
            })
            _ledger.append_entry(
                source=ctx.manifest.source,
                file_type=ctx.manifest.file_type,
                original_tokens=ctx.manifest.original_tokens,
                optimized_tokens=ctx.manifest.optimized_tokens,
                elapsed_seconds=final_elapsed,
            )
        return ctx


class _StageTimer:
    """Context manager that records elapsed time for a named stage."""

    def __init__(self, store: dict[str, float], name: str):
        self._store = store
        self._name = name
        self._start = 0.0

    def __enter__(self):
        self._start = time.perf_counter()
        return self

    def __exit__(self, *_):
        self._store[self._name] = round(time.perf_counter() - self._start, 3)
