## demand_pain
dimension: demand_pain
version: 1
scale: 0-5            # higher is better for the student
anchors:
  5: "Five or more independent sources on 2+ platforms show the same recurring problem, with growth in the last 6 months."
  4: "Four or more independent sources on 2+ platforms show the problem; growth is flat or unknown."
  3: "Two or three sources show the problem, no clear growth."
  2: "Two sources, or several sources that describe slightly different problems."
  1: "A single weak or old mention."
  0: "No evidence of the problem."
features: [n_sources, n_platforms, complaint_count, trend_growth]
output_schema: score, confidence, evidence_ids, reason
# One worked example per level (illustrative, written by the team; the ids are not real cards). The prompt uses the anchors only.
examples:
  - level: 5
    input: "IDEA: turn lecture slides into flashcards. EVIDENCE: [d1#c0] HN Ask thread (2026-09): 'I retype slides into Anki every week'; [d2#c0] Reddit r/GetStudying (2026-10): same complaint; [d3#c0] dev.to (2026-10): 'I built a script for this'; [d4#c0] GitHub issue (2026-11): slide export request; [d5#c0] HN Show (2026-11): another attempt. Mentions rose from 1 to 4 per month."


## competition
dimension: competition
version: 1
scale: 0-5            # 5 = few or weak direct competitors, room to enter
anchors:
  5: "No direct competitor found in the knowledge base; only adjacent tools."
  4: "One or two small or stale direct competitors."
  3: "Several competitors, none dominant, or one strong competitor with clear gaps."
  2: "A few established competitors with funding and active development."
  1: "A crowded niche with well-funded incumbents."
  0: "A dominant incumbent offers the same core features for the same user for free."
features: [n_competitors, max_funding_usd, max_similarity, niche_saturation]
output_schema: score, confidence, evidence_ids, reason
# One worked example per level (illustrative, written by the team; the ids are not real cards). The prompt uses the anchors only.
examples:
  - level: 5
    input: "IDEA: hive inspection log for beekeepers. EVIDENCE: [c1#c0] a spreadsheet template and a general farming notebook app (adjacent tools, not hive-specific)."
    expected: {score: 5, evidence_ids: ["c1#c0"]}
    reason: "Only adjacent tools exist; no direct competitor in the evidence."
  - level: 4
    input: "IDEA: PR checklist generator. EVIDENCE: [c1#c0] 

## differentiation
dimension: differentiation
version: 1
scale: 0-5            # 5 = a clear gap that existing products do not address
anchors:
  5: "A gap confirmed by several complaints about existing products; the idea addresses it directly."
  4: "A clear gap named in one or two complaints; the idea addresses it."
  3: "The idea differs in audience or approach from the nearest product (needed to pass the Duplicate gate)."
  2: "Small differences only (price, branding, minor features)."
  1: "Nearly the same as an existing product."
  0: "A renamed copy of an existing product."
features: [max_similarity, gap_complaints, n_competitors]
output_schema: score, confidence, evidence_ids, reason
# One worked example per level (illustrative, written by the team; the ids are not real cards). The prompt uses the anchors only.
examples:
  - level: 5
    input: "IDEA: slide-to-flashcards that keeps diagram labels. EVIDENCE: [g1#c0] complaint: 'existing exporters drop the diagrams'; [g2#c0] complaint: 'labels get lost'; [g3#c0] issue asking for diagram support."
    expected: {score: 5, evidence_ids: ["g1#c0", "g2#c0", "g3#c0"]}
    reason: "Several complaints name the same gap in current tools and the idea ad

## feasibility
dimension: feasibility
version: 1
scale: 0-5            # 5 = fits this student's hours, skills and compute with margin
anchors:
  5: "Estimated effort is under 60% of the student's hours and every needed skill is already known."
  4: "Effort is 60-80% of the hours; at most one skill is new."
  3: "Effort is 80-95% of the hours, or two skills are new."
  2: "Effort is about all the hours (95-100%), or the compute needed is borderline."
  1: "Effort exceeds the hours by a little, or a core skill is missing."
  0: "Effort far exceeds the hours, or the compute class is not available."
features: [effort_ratio, skill_overlap, compute_ok]
output_schema: score, confidence, evidence_ids, reason
# One worked example per level (illustrative, written by the team; the ids are not real cards). The prompt uses the anchors only.
examples:
  - level: 5
    input: "PROFILE: 10 h/week x 12 weeks, team 2 (240 h), python and react. IDEA: PR checklist action. EVIDENCE: [f1#c0] comparable action built in two weekends. Estimated effort 60 h (25%)."
    expected: {score: 5, evidence_ids: ["f1#c0"]}
    reason: "Effort is far below 60% of the hours and the skills are known."
  - level: 4
    input: "PROFIL

## risk
dimension: risk
version: 1
scale: 0-5            # 5 = no legal, privacy, safety or platform-dependency concern
anchors:
  5: "No personal data, no regulated domain, no dependency on a single platform's goodwill."
  4: "Minor concern (public data only, or one replaceable API)."
  3: "Stores ordinary personal data, or depends on one platform's API terms."
  2: "Sensitive data (location, finance) or a platform that restricts this use."
  1: "Regulated domain (health, children, payments) needing compliance work."
  0: "A legal or safety blocker: the idea cannot lawfully or safely ship as described."
features: [risk_flags, platform_dependency]
output_schema: score, confidence, evidence_ids, reason
# One worked example per level (illustrative, written by the team; the ids are not real cards). The prompt uses the anchors only.
examples:
  - level: 5
    input: "IDEA: CLI that diagnoses a project's dev environment. EVIDENCE: [r1#c0] runs locally, no personal data, no third-party API."
    expected: {score: 5, evidence_ids: ["r1#c0"]}
    reason: "No personal data, no regulated domain, no platform dependency."
  - level: 4
    input: "IDEA: release-notes bot using the GitHub API. EVIDENCE:

## learning
dimension: learning
version: 1
scale: 0-5            # 5 = teaches skills the student wants and shows well on a CV
anchors:
  5: "Uses 2+ of the student's target skills and ends in a deployable, demoable product."
  4: "Uses one target skill and ends in something demoable."
  3: "Useful practice but little that is new or impressive."
  2: "Mostly repeats skills the student already has."
  1: "Little learning; mostly configuration or data entry."
  0: "No learning value for the student's stated interests."
features: [skill_gain, demo_value]
output_schema: score, confidence, evidence_ids, reason
# One worked example per level (illustrative, written by the team; the ids are not real cards). The prompt uses the anchors only.
examples:
  - level: 5
    input: "PROFILE: wants Kubernetes and React, goal portfolio. IDEA: multi-service app with a React UI deployed on k8s. EVIDENCE: [l1#c0] job posts asking for both skills."
    expected: {score: 5, evidence_ids: ["l1#c0"]}
    reason: "Uses two target skills and ends in a deployable demo."
  - level: 4
    input: "PROFILE: wants to learn React. IDEA: alt-text checker with a React dashboard that can be demoed."
    expected: {score: 4, evide

