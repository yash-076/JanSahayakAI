# Universal Intake, Triage & Routing Engine

Source: challenge screenshot supplied by the user on 2026-12-08. This is a
transcription; the original image attachment was not available as a local file.
The figures below are from the challenge brief and have not been independently verified.

## The challenge

The CM Helpline (1076) and Jansunwai portal take in hundreds of thousands of
grievances a month across 75 districts, routed mostly by hand. Officials have no
visibility into recurring issues, chronic department backlogs, or seasonal spikes —
and the identical shape of problem shows up wherever unstructured citizen input
needs sorting, not only in grievances.

## What a good solution does

An engine that takes a complaint — spoken in Awadhi, typed, or a photo of an
unfinished anganwadi building — classifies it, estimates urgency and resolution
time, routes it to the correct desk, and rolls patterns up to officials. One
pipeline, reusable across input types.

## Agreed product scope

The user explicitly asked that JanSahayak AI stick to this solution. Treat this
brief as the product scope for future work; reassess proposed features against it.
The core flow is input → normalization → classification → urgency and resolution
estimate → configured desk routing → tracking and aggregate insights.

Sarvam handles speech recognition and spoken replies. Gemini handles structured
analysis. Routing remains deterministic and low-confidence decisions need human
review. Do not claim official portal integration, verified Awadhi accuracy, or
historical resolution prediction until those capabilities have been demonstrated.

## Implementation priorities

Status is based on source inspection and the tests/live checks completed so far,
not a claim that every existing capability has been validated with real users.

| Priority | Capability | Current position and acceptance target |
| --- | --- | --- |
| P0 | Unified text, voice, and photo intake | Text and voice exist. Add photo-led intake that extracts visible facts, asks for missing details, and enters the same pipeline. Existing evidence upload is not photo-led intake. |
| P0 | Awadhi access and transcript confirmation | Sarvam Hindi/English works. Evaluate consented Awadhi samples; let citizens correct transcripts and confirm important details. Do not label Hindi support as validated Awadhi support. |
| P0 | Structured multi-issue classification and routing | Core exists. Show category, desk, location, urgency, reason, and review status. Expand the fixed taxonomy and configured desk mapping for unfinished anganwadi/public-building complaints. |
| P0 | Resolution-time estimate | SLA deadlines exist. Display a clearly labeled SLA target now; add a historical estimate only with enough relevant resolved cases, sample count, and uncertainty. |
| P0 | Complete officer workflow | Existing tracking, priority, referral, escalation, review, and verification need a coherent demonstrated flow from submission to citizen confirmation. |
| P1 | Duplicate and recurrence intelligence | Existing clustering/root-cause foundations. Demonstrate related complaints linked without losing individual citizen IDs; label hypotheses as suggestions. |
| P1 | Backlog and spike intelligence | Department counts exist. Add backlog age bands, overdue share, arrival versus closure trends, and district/category filters. Compare against a stated baseline; seasonal claims require multi-season history. |
| P1 | Trust and recovery | Existing PII masking/audit/review. Show corrections, reasons, retry behavior, and that provider failure does not create a false success. |
| P1 | Measurable demo and reusable engine | Show text, speech, and photo reaching the same structured schema. Report measured routing accuracy, critical-case recall, transcript correctness, and latency on a labeled sample set. Label synthetic datasets. |

## Demo target

Submit an Awadhi recording and confirm its transcript; route a mixed complaint to
the configured desks with explained urgency and a labeled time target; submit a
photo of unfinished public infrastructure through the same pipeline; show a
related complaint cluster and an increasing backlog; finish with an officer
action and citizen-visible status. Use only working, tested steps in the live demo.

The event's actual scoring rubric and remaining build time are still unknown.
This is an implementation recommendation, not a guarantee of winning.

## Implementation update after full-build authorization

The user subsequently authorized all listed features and a complete UI restructure.
The new feature-based frontend and `app/intelligence` implement editable photo
intake, mandatory voice preview, infrastructure categories, assignment, timelines,
SLA/historical guidance, district/category operational filters, weekly demand flags,
prior-year context gated on available history, quality evaluation and result export.
See `ARCHITECTURE.md` and `HACKATHON_SUBMISSION.md` for the current implementation,
actual judging rubric, deadline and remaining field-validation requirements.
