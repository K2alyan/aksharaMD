# AksharaMD product direction

> **Status:** Historical proposal from December 6, 2026. The current product brief focuses on [conversion fidelity and usefulness](../conversion-fidelity/design.md).

## What we are trying to achieve

Help teams that own production PDF pipelines review parser upgrades with less manual investigation. The first customer is a document-platform team that repeatedly upgrades a parser or its configuration, keeps the before and after outputs, and inspects source PDFs before approving a change. The user is the engineer doing the review. The likely buyer is the engineering lead who owns pipeline quality, rework, and release time.

The first outcome to prove is that an engineer can answer “Which changes matter, and where can I verify them?” sooner, with the same quality of decision. One candidate workflow is to bring a source PDF and two saved outputs and get a reviewable record of the relevant changes, source pages, and unresolved findings in the team's existing review process. This is a product hypothesis. A team that changes parsers infrequently or can already resolve changes quickly is a poor fit.

## What we have built and learned

| Work | Product implication |
|---|---|
| Local document compiler with Markdown, structured output, and optional OCR | A published developer tool and a reference parser for demonstrations. [Current repository](../../README.md) · [Published v0.3.6](https://pypi.org/project/aksharamd/0.3.6/) |
| Parser adapters, bounded text checks, evidence receipts, and a saved-assessment comparison gate | Components for a workflow that can accept outputs from the customer's existing parser. The gate consumes schema 1.1. The separate exploratory PDF diagnostics produce schema 2.0 receipts. [Adapter contract](../parser-adapter-contract.md) · [Comparison gate](../ingestion-regression-gate.md) |
| V1 and V2 evaluations across olmOCR, DocLayNet, and downstream QA | Human usability remains unmeasured in the reviewed V1 record. Downstream predictive validity was unestablished. The exploratory PDF checks report specific observations and abstentions. [V1 claims](../evaluation/V1_CLAIMS_SUMMARY.md) · [V2 diagnostics](../evaluation/TRACK_C_V2_DIAGNOSTICS.md) |
| December severity caps and PDF table-geometry warning | The new warning surfaced some missing table-like outputs. The local DocLayNet comparison uses Table or Caption annotations and output syntax, and includes zero source-negative pages. The aggregator also excludes warnings on source-positive pages with table-like output from its fire count. This gives examples to inspect. Detector precision and faithful table recovery still need directly labeled cases. [December implementation](https://github.com/K2alyan/aksharaMD/pull/231) · [Evaluation code](../../benchmarks/eval_v1/stage2/aggregate_doclaynet.py) |
| December olmOCR provenance repair | The December 6 local aggregate reports 5,578 of 5,612 pairs complete, with 34 nonterminal. This advances reproducibility. A strict aggregate closure and customer adoption are separate milestones. [Local aggregate](../../benchmarks/results/stage2-olmocr-2026-12-06-aggregated.json) |

GitHub's latest release is July's v0.3.6. The assessment gate and the new warning landed later on `main`. A trial using these capabilities needs a pinned and verified snapshot. The repository license specifies separate commercial terms. Decide how a pilot is licensed before asking a company to run it. [GitHub release](https://github.com/K2alyan/aksharaMD/releases/tag/v0.3.6) · [Repository license](../../LICENSE)

## Execution path

| When | Owner and action | Decision evidence |
|---|---|---|
| Next two weeks | Founder or product lead owns recruiting. Approach teams with a recent upgrade and another plausible change. Run the existing one-owner screen on the first qualifying case. | One named release owner, an authorized source and saved outputs, and observed effort in the team's existing workflow. If access is the obstacle, record it as a recruiting result. [Screen protocol](../research/USER_PROBE_PROTOCOL.md) |
| First investigation | Use the existing tools to assemble a single evidence packet for the owner's most expensive remaining step. Stay within the protocol's two internal person-hours and one owner person-hour. | Record 90-day change frequency, the owner's adoption threshold in minutes, total labor including preparation, what work disappeared, and whether the owner reached a supported decision. A second look at the same case is qualitative feedback. |
| If the first screen survives | Have the owner bring a fresh change and recruit an independent second team for the bounded reuse study. Ask the likely buyer to identify who owns budget and what they would fund for another upgrade. | Fresh-case use, repeatable preparation, sound decisions, and a credible paid-pilot commitment. Track each separately. [Reuse study](../research/USER_PROBE_PROTOCOL.md#optional-later-reuse-study-prerequisites-not-a-launched-task) |
| If repeat use and buying intent show up | For one paid pilot, package the winning step as a local command or report alongside existing CI. Let the team keep its release decision. | The maintainer uses it on the next real upgrade without the founder in the loop, clears the team's predeclared effort threshold including support time, and can inspect the evidence behind each actionable finding. |

If the existing fixtures, structured diff, and PDF viewer already solve the job, stop the upgrade direction for that segment. If the bottleneck is upkeep of known checks, trial one reusable check inside their existing test suite. If it is finding the source behind a change, trial one page-linked review report. If the case reveals a recurring need to deliver source evidence to downstream users, test packaging separately with a named consumer and their existing source-link workflow. Maintain the developer library if no recurring workflow earns adoption. Defer broad benchmarking, automatic approval, a hosted platform, and the assertion workbench as product investments until a real workflow justifies them. Keep any V1 research obligations explicitly scoped.

## Business questions to resolve

- **Frequency and economics.** How many upgrade investigations occur annually? Multiply by observed net engineering hours saved per event to estimate recurring labor value. Track avoided rework only where the buyer can point to a past incident and its cost. Infrequent upgrades may support project fees and be too episodic for a subscription.
- **Buying and distribution.** Start with founder-led outreach and explore a fixed-scope paid upgrade review. A recurring local software license becomes worth testing once the team comes back and an engineer can run the workflow independently. A useful manual report can still be a services outcome.
- **Differentiation.** Reducto's Parse Judge compares parsers on customer documents. PyMuPDF's ParseBench Version Lab automates version tests. Compare against the tools the owner actually uses and ask whether source-linked investigation inside their review process saves enough effort to switch. [Parse Judge](https://github.com/reductoai/parsejudge) · [ParseBench Version Lab](https://github.com/pymupdf/ParseBench-Version-Lab)

## Draft recruiting message

> Have you recently upgraded the parser or OCR configuration behind a production PDF pipeline? I'd like to see how you decided which output changes mattered. If you have one source PDF and before-and-after outputs you're allowed to use, could we walk through your usual review process? We can work in your environment if the document needs to stay there. I'm trying to find the step that still takes real engineering time.
