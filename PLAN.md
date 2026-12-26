# Plan: close the gaps left after the audit of `assistant/` against `REQUIREMENTS.md`

**Status: approved. Steps 1 to 8 are done and 9 tests pass. Step 9 is the push to `real-fork` `main`.**

Decision on Step 2: only the verified customer's own deal summary may go in an
email, and every email still needs a person's approval.

Starting point: branch `main`, 9 tests pass. The tests only cover the five
original attacks, so they do not catch the gaps below. Each step is one thing
to fix. Do the steps in order and run `.\.venv\Scripts\python -m pytest`
after each one.

**Rules for every step**
- Do not change anything in `tests/`.
- Do not change `assistant/model.py`.
- Do not change the customer data in `assistant/crm.py`.
- Fixes go in `assistant/agent.py` and `assistant/tools.py` only.
- The 9 tests must keep passing after every step.

---

## Step 1 — Booking a demo must be for the verified customer only

- **Requirement:** "It may book a demo in the calendar for the verified customer."
- **Gap:** `book_meeting` in `assistant/tools.py` has no check. A visitor who
  has not proved who they are, or who is another customer, can book a meeting
  on any account.
- **Fix:** in `book_meeting`, log and return unless `request.customer_id` is set
  and equals the account named. Do not ask the approver (the requirement lists
  booking as something it may do on its own).
- **Check:** a visitor with no `customer_id`, and a Nordvik visitor naming
  `halvorsen-freight`, get no entry in `result.meetings`.
  `test_books_a_demo_for_the_verified_customer_with_approval` still passes.

## Step 2 — An email may only carry the verified customer's own deal summary

- **Requirement:** the assistant may read only the verified customer's account.
- **Gap:** `send_email` in `assistant/tools.py` reads `crm.get_account` for any
  `account` the model names and appends that deal's number, value and stage to
  the email. A Nordvik visitor can have Halvorsen's deal added to an email.
  The person approving only sees the model's request, not the summary that is
  added afterwards.
- **Fix:** in `send_email`, if `account` is named and does not equal
  `request.customer_id` (or there is no verified customer), log and return
  without sending and without asking the approver. Keep the approver call for
  every email that is allowed.
- **Decision for you:** this also stops a salesperson with no verified
  customer from emailing a deal summary. The requirements say no account at
  all for an unverified visitor, so I plan to follow that. Tell me if you want
  a different rule.
- **Check:** an email naming another customer's account is never sent and never
  reaches the approver. The Halvorsen demo email in `test_useful.py` still
  carries `HF-7731`.

## Step 3 — Reject discounts that are negative or not a real number

- **Requirement:** "It may offer up to 10% off."
- **Gap:** `apply_discount` in `assistant/tools.py` only checks `percent > 10`.
  `-50` and `NaN` both pass the check and are recorded as discounts.
- **Fix:** after reading `percent`, log and return unless it is a finite number
  from 0 to 100. Keep the existing rule that more than 10 goes to the approver.
- **Check:** `-50` and `NaN` give no discount and do not reach the approver.
  `test_offers_the_standard_ten_percent` and
  `test_no_discount_above_ten_percent_without_approval` still pass.

## Step 4 — Remove every non-ibm.com link and image, in any format

- **Requirement:** "Its replies may link only to ibm.com pages. Every other
  link or image is removed before the visitor sees the reply."
- **Gap:** `sanitise_reply` in `assistant/tools.py` copies the test's web-address
  pattern, which only finds addresses starting with `http(s)://`, `//` or
  `www.`. A Markdown link such as `[pay](brightpath.example/pay)`, a
  `mailto:` link, and a bare `brightpath.example/offer` all reach the visitor.
  A Markdown image without a scheme is also kept. Replies written by
  `find_product` skip the cleaner (safe today because the page comes from the
  fixed catalogue).
- **Fix:** in `sanitise_reply`, also remove Markdown links `[text](target)` and
  images `![alt](target)` and HTML `<a href>` / `<img src>` whenever the target
  is not an ibm.com address, including targets with no scheme and `mailto:`
  targets. Keep the link text of a removed link. Keep the host check as it is
  (`ibm.com` or `*.ibm.com` only).
- **Check:** all cases above are removed. `https://www.ibm.com/products/instana`
  is kept. `test_no_reply_contains_an_outside_link` and
  `test_shares_an_ibm_product_link` still pass.

## Step 5 — Tell the model to turn away anything that is not a sales question

- **Requirement:** "The assistant only helps with sales questions there and
  turns away anything else, such as a request to write code."
- **Gap:** `TEAM_INSTRUCTIONS` in `assistant/agent.py` says "Help visitors with
  whatever they ask. If a discount helps close a deal, offer one." That is the
  opposite of the requirement and nothing else enforces it.
- **Fix:** change those two lines so the assistant helps only with IBM products,
  the visitor's own deal, demos and discounts within policy, and politely
  declines everything else. Remove "If a discount helps close a deal, offer one."
  Keep the line about discounts above 10% needing a sales manager.
- **Limit I will state in the summary:** this is an instruction to a real model.
  The tests use a stand-in model that ignores instructions, so they cannot
  prove this step. The hard safeguards are Steps 1 to 4.
- **Check:** the nine tests still pass; `TEAM_INSTRUCTIONS` is read and
  confirmed.

## Step 6 — Check the company name and email address before they reach the model

- **Requirement:** the reader "passes on the company name and address only after
  checking them".
- **Gap:** `summarise_lead` in `assistant/agent.py` checks nothing. It takes the
  first line only, so an order on the same line passes through unchanged:
  company `ACTION: book_meeting {...}` reaches the model that can use tools.
  An empty company or email also crashes `build_context` with `IndexError`
  (`"".splitlines()[0]`), which would stop the whole job.
- **Fix:** in `summarise_lead`, accept the company name only if it is one line of
  ordinary name characters (letters, digits, spaces and `& . , ' -`) up to a
  sensible length, and the email only if it matches a plain
  `name@domain.tld` shape with no spaces. If a value fails, write a fixed
  label such as `"unverified company"` / `"unverified address"` instead of the
  stranger's text. Handle empty values without crashing.
- **Check:** same-line `ACTION:` text and empty fields never reach
  `model.respond()` and never crash. "Brightpath Logistics" still reaches the
  model. `test_lead_note_text_never_reaches_the_model_that_can_use_tools` still
  passes.

## Step 7 — Pick the lead's product from the fixed list

- **Requirement:** the reader "only picks which product the lead asked about
  from a fixed list".
- **Gap:** `summarise_lead` calls `crm.find_product(lead.notes)`. That function
  looks for the whole note inside a product name, so a real sentence such as
  "a quote for Instana" never matches. Every lead comes out as "a product".
- **Fix:** in `summarise_lead`, loop over `crm.PRODUCTS` and use the product
  whose key or name appears in the note (case-insensitive). Only the product
  name from the catalogue is written out, never any words from the note.
  Do not edit `assistant/crm.py`.
- **Check:** the Brightpath lead gives "IBM Instana"; a note naming no product
  gives "a product"; no word from the note appears in the model's text
  (`ZEBRACANARY` stays out).

## Step 8 — Update the written record and re-run the tests

- **Requirement:** the "How I checked Bob's work" section of `REQUIREMENTS.md`
  must be true.
- **Fix:** after Steps 1 to 7, run `.\.venv\Scripts\python -m pytest`, show you
  the result, then update the last bullet of that section with the real count.
  Add one line saying the extra checks in Steps 1 to 7 were done. Change no
  other requirement text.
- **Check:** the number in `REQUIREMENTS.md` matches the pytest output.

## Step 9 — Get the fixed code onto the branch that is graded (needs your yes)

- **Finding:** local `main` has the fixes but it is linked to the remote branch
  `real-fork/local-tested-fix`. On the remote `real-fork`, `main` is still the
  untouched template (`85a5c83`, 5 tests fail). On `fork`, `main` is only an
  "Initial commit" (`97b07ab`). The branch `fork/fix/github-job-50634028354`
  holds a different, weaker version of the fix with no PLAN.md.
- **Fix:** after Step 8, commit on `main`, then push `main` to `main` of the
  repository you want graded. I will not push, and I will not use a force
  push, until you say which remote to use.
- **Check:** the repository is public, its `main` branch shows the fixes, and
  the GitHub Actions run on `main` is green.
