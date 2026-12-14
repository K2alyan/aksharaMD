"""Local conversational console. Stored notes never enter model prompts."""

import argparse
import sqlite3
import sys
from http.client import HTTPException
from pathlib import Path

from factory.policy import Blocked, require

from .advisor import checked
from .context import preview, references, retrieve, search_repo
from .director import concise, draft, follow_up, latest, report, run
from .literature import papers
from .permissions import Session
from .store import Store

HELP = """Write a private thought to save locally, or use:
 /value TEXT       record a product principle
 /decision TEXT    record a founder decision
 /session          authorize 5 ordinary questions for 15 minutes
 /end              end session permission immediately
 /context TEXT     preview the selected summaries and sources locally
 /repo TEXT        search pinned repository evidence locally
 /papers TEXT      search Crossref titles and DOIs after separate consent
 /once TEXT        always require one-turn confirmation
 /ask TEXT         discuss a shareable question with Claude (one call)
 /research TEXT    propose and coordinate science, alternatives and independent challenge
 /follow TEXT      continue the last discussion with visible context
 /revise TEXT      re-evaluate a revised position with fresh reviews
 /delegate [TEXT]  preview local work packages with read-only GitHub matching
 /work [PLAN]      show handoffs or record PLAN PACKAGE ACTION [receipt]
 /ops [PLAN]       local delivery metrics, holds and review findings
 /resume           continue the current brief after confirmation
 /report           show findings, open questions and remaining budget
 /history          all revisions and previous findings
 /archive [name]   list or read verified historical records locally
 /quit             close and keep state
Private notes, decisions and archive contents are never attached to a consultation.
Only enter approved non-sensitive summaries in /ask and /research. No credentials."""


def open_store(home: Path) -> Store:
    store = Store(home / ".aksharamd-advisory")
    folder = home / "AksharaMD-Strategy"
    if folder.exists() and not any(e["kind"] == "archive" for e in store.history()):
        store.migrate(folder)
    return store


def display_archive(store: Store, name: str) -> str:
    docs = store.documents()
    if not name:
        return "\n".join(docs) or "No imported checkpoint."
    require(name in docs, "Unknown record")
    return "\n".join("".join(c for c in line if c.isprintable()) for line in docs[name].splitlines())


def console(store: Store, read=input, write=print) -> None:
    session = None
    write(concise(store, opening=True))
    while True:
        try:
            line = read("\nFounder > ").strip()
            if not line:
                continue
            cmd, _, text = line.partition(" ")
            if cmd == "/quit":
                return
            if cmd == "/help":
                write(HELP)
            elif cmd == "/session":
                session = None
                session = Session.authorize(read)
                write("Ordinary questions enabled. Keep nonpublic data out of /ask.")
            elif cmd == "/end":
                session = None
                write("Session permission ended.")
            elif cmd == "/context":
                cards = retrieve(store, checked(text))
                write((preview(cards) + "\n" + references(cards)).strip() or "No matching evidence.")
            elif cmd == "/repo":
                write(search_repo(checked(text)))
            elif cmd == "/papers":
                try:
                    write(papers(text, read))
                except (OSError, HTTPException, ValueError, KeyError, IndexError, TypeError):
                    write("Crossref unavailable or invalid response. No result accepted.")
            elif cmd in ("/report", "/history"):
                write(report(store, cmd == "/history"))
                if any(e["kind"] == "handoff" for e in store.history()):
                    from .delegation import progress

                    write(progress(store.history()))
            elif cmd == "/ops":
                from .operations import overview

                write(overview(store.history(), text))
            elif cmd in ("/delegate", "/work"):
                from .delegation import command

                command(store, cmd, text, read, write)
            elif cmd == "/archive":
                write(display_archive(store, text))
            elif cmd in ("/value", "/decision"):
                store.append(cmd[1:], text=checked(text))
                write("Recorded locally. What evidence would change this decision?")
            elif cmd in ("/follow", "/revise"):
                allowed = (
                    cmd == "/follow" and session and session.last_key == latest(store.history()).get("key")
                )
                obj = follow_up(store, text, research=cmd == "/revise")
                if allowed:
                    run(store, obj, read, session=session)
                else:
                    run(store, obj, read)
                write(concise(store))
            elif cmd in ("/ask", "/once", "/research", "/resume"):
                obj = (
                    latest(store.history())
                    if cmd == "/resume"
                    else draft(
                        store, text, 3 if cmd == "/research" else 1, chat=cmd != "/research", confirm_replace=read
                    )
                )
                if cmd == "/ask" and session:
                    run(store, obj, read, session=session)
                else:
                    run(store, obj, read)
                write(concise(store))
            else:
                require(not cmd.startswith("/"), "Unknown command. Try /help")
                store.append("note", text=checked(line))
                write(
                    "Saved privately. What would count as success? Use /ask for a shareable question or /research for a bounded review."
                )
        except Blocked as exc:
            write(f"Paused | {exc}")
        except (EOFError, KeyboardInterrupt):
            return


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", default="resume", choices=("resume", "status", "history", "ops"))
    args = parser.parse_args()
    try:
        store = open_store(Path.home())
        if args.mode == "resume":
            require(sys.stdin.isatty(), "Use a supervised interactive terminal")
            console(store)
        elif args.mode == "ops":
            from .operations import overview

            print(overview(store.history()))
        else:
            print(report(store, args.mode == "history"))
    except (Blocked, OSError, ValueError, sqlite3.Error) as exc:
        print(
            "Strategy unavailable:", exc if isinstance(exc, Blocked) else type(exc).__name__, file=sys.stderr
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
