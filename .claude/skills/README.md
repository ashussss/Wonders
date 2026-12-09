# Marketing skills for Claude (ShowUp AI)

Third-party agent skills, vetted and vendored on 2026-12-09. All are markdown instructions; the only script is `webinar-marketing/scripts/webinar_funnel_scorer.py` (Python stdlib only, no network).

| Skill | Use it for | Source |
|---|---|---|
| webinar-marketing | Plan/rescue a webinar funnel: promotion, show-up, follow-up; funnel scorer | alirezarezvani/claude-skills @ 40b19f3 (MIT) |
| events | Webinars/events: show-up rates, follow-up | coreyhaines31/marketingskills @ 911ac97 (MIT) |
| emails | Reminder, nurture, onboarding, win-back sequences | same |
| referrals | Refer-a-friend / invite loops for registrations | same |
| cro | Landing and registration page conversion | same |
| signup | Signup and trial flow friction | same |
| launch | Product Hunt and feature launches | same |
| lead-magnets | Guides/checklists that pull registrations | same |

Shared product context for these skills lives in `.claude/product-marketing.md`.
To update a skill, re-copy its folder from the source repo and review the diff.
