# Stakeholders: who can say no

DRAFT. Only the adjusters are known from the data. Everything else is a role to identify in discovery, not a person. TO CONFIRM.

| Who | Role | RACI | Veto | Wants | How we lose them |
|-----|------|------|------|-------|------------------|
| Claims adjusters (alice, bob, carol, david, eve per `assigned_adjuster`) | Handle claims day to day | R | quiet | Fewer missing-document chases, less rework | A tool that adds steps or second-guesses them without evidence |
| Claims leadership | Owns claim outcomes and the pilot | A (TO CONFIRM) | none | Faster, consistent handling | Overpromising on automation |
| Special investigations unit | Takes fraud referrals | C | quiet | Fewer false referrals, enough detail to act | A flood of low-quality referrals |
| Compliance / legal | Denials and payment authority | C | **hard** (TO CONFIRM) | Adverse decisions stay human and documented | An agent that decides a denial |
| IT / security | Access to claims, policy and document systems | C | **hard** (TO CONFIRM) | Least privilege, audit | Asking for production data early |

## Notes

- The agent's scope model mirrors the adjusters: a key is an adjuster seat and sees only their own claims (`docs/api-reference.md`).
- Veto levels above are guesses from how comparable engagements work. Confirm each in discovery.
