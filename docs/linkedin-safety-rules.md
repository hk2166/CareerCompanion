# LinkedIn outreach: account-safety rules

How our outreach tool (CareerCompanion) messages LinkedIn connections while
keeping the account as safe as possible.

> **Read this first.** LinkedIn's User Agreement does not allow automated
> scraping or messaging. Nothing below makes it allowed, and nothing makes it
> undetectable. These rules keep volume and behaviour close to a careful
> person's, which lowers the chance of a restriction without removing it. Use
> them only on your own account, with your own 1st-degree connections, for
> messages you would happily write by hand.

---

## 1. Who gets a message

- **Only your 1st-degree connections.** Never strangers, and never connection requests.
- **Filtered by headline**: founders, co-founders, CEO/CTO/CFO/COO, "chief", "head of", and "Building @X".
- **Only graduates with real experience**: their profile must show a finished bachelor's (or higher) degree and at least 12 months of non-internship work. Students are ruled out from the headline first ("Student", "Intern", "'27"), and everyone else's profile is read slowly to check. Unclear dates count as little as possible.
- **One person per company.** Two co-founders comparing the same pitch is worse than one good message.
- **Nobody at your own current or past employers.**
- **No cold "Hi" into an existing chat.** If you already have a conversation with someone, nothing is sent until you have read it and chosen "Send anyway".

## 2. What gets sent

- **Short.** About 40 words in total.
- **Sent as three chat bubbles**, a few seconds apart, the way people text:
  1. a greeting on its own ("Hi Simon"),
  2. one line: a specific detail from *their* headline plus one real project of yours that fits their space,
  3. one simple question (a short call, internships, who to talk to).
- **Personal, never templated.** The greeting and the ask vary. A checker flags any 8-word phrase reused from recent messages, because the same text sent to many people is what spam filters look for.
- **No links, emojis, hashtags, or invented facts.** Every number must come from your real resume.
- **A human approves every message before it can go out** (the default).

## 3. How much, and when

| Limit | Default | Why |
|---|---|---|
| Warm-up | 5 per day at first, +2 for each earlier day you sent | No sudden jump in activity |
| Daily cap | 15 people per day (after warm-up) | Low steady volume |
| Weekly cap | 50 in any rolling 7 days | No bursts across days |
| Sending hours | Mon-Fri, 10:00-19:00 | When a person would message |
| Gap between people | random, 90-240 seconds | No machine-regular rhythm |
| Gap between bubbles | 2.5-8 seconds, plus typing time | Like someone typing the next line |

Sending stops on its own when any of these is reached, and the browser isn't
even opened when none of them allows a send.

## 4. How the browser behaves

- **A real, visible Chrome window** with a saved session. You log in once by hand (2FA is fine). The tool never types your password, and no password is stored.
- **Reads before it acts.** It opens the profile, pauses 2.5-6 seconds, skims down and back up, then clicks Message.
- **Mouse** moves along curved paths at uneven speed with slight jitter, and clicks a random point inside the button.
- **Scrolling** uses the mouse wheel in uneven steps, sometimes scrolls back up, and sometimes pauses longer as if reading.
- **Typing** averages about 90 ms per key with variation, pauses longer after punctuation, and sometimes pauses between words.
- **Between people** it sometimes scrolls the feed for a while instead of going straight to the next profile.
- **Checks itself.** It confirms the profile and the open chat belong to the intended person, and that the typed text matches what was approved, before pressing Send.
- Chrome's "controlled by automation" flag is turned off. That hides one obvious marker only; automation can still be detected in other ways.
- The cursor shown on the dashboard's live view is drawn on the dashboard. LinkedIn never sees it, and it has no effect on detection.

## 5. When it stops

- **Any LinkedIn pushback stops everything immediately**: a checkpoint, login or authwall redirect, or text like "unusual activity", "temporarily restricted", "verify you're human" or "reached the weekly limit".
- **3 failures in a row** stop the run.
- **A message is never retried automatically**, so nobody gets it twice. If a send stops halfway, the parts already sent are recorded and a retry continues from the next part.
- **A Stop button** ends the run after the message in progress.
- **Only one browser job runs at a time.**

## 6. What we deliberately don't do

- No fake or multiple accounts.
- No proxies, IP rotation or fingerprint spoofing.
- No CAPTCHA solving. If LinkedIn asks for verification, a human does it, and then we slow down.
- No connection-request campaigns, and no messages to people you aren't connected to.
- No scraping beyond your own connections list. One full read, then work from the saved list instead of re-scraping.
- No bulk or unreviewed sending by default.

## 7. What actually gets accounts restricted

LinkedIn mostly judges what it sees on its servers, not how the mouse moves:

1. **How people react.** Ignored messages, and especially recipients clicking "I don't know this person" or "report spam", matter most. Relevant people and genuinely personal messages are the best protection.
2. **Volume and bursts.** This is why there are daily, weekly and warm-up limits.
3. **Repetition.** The same text to many people. This is why the messages vary.
4. **Unusual sessions.** Logins from new places, or activity at odd hours.

## 8. If LinkedIn shows a warning

1. Stop all automation for at least several days.
2. Use LinkedIn normally, by hand, in the meantime.
3. When you resume, restart the warm-up and keep the daily cap lower (10 or less).
4. Don't run outreach every single day. A few days a week is safer.

---

*Settings live on the dashboard under LinkedIn → Safety. Full technical notes
are in [linkedin-outreach.md](linkedin-outreach.md).*
