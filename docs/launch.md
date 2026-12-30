# Launch kit

Use the public URL of the new source-only repository in place of [repo link]. Attach the square video to each post. The animation uses fictional jobs, people and addresses. The draft copy assumes the repository is already public.

## X

I open-sourced CareerCompanion, a local dashboard for my job search.

It checks job boards on a schedule, finds work emails and drafts from my CV. I review the drafts and confirm each Gmail batch.

macOS + Windows · Python · MIT

[repo link]

## LinkedIn

Which roles opened this week? Who have I already emailed? I built CareerCompanion to answer both questions in one place, and I’ve open-sourced it.

I can schedule a search, pick the job sources I care about and review draft emails alongside the CV I plan to attach. Before a batch goes out, I can see which Gmail accounts will send it and how much capacity each has left.

The dashboard runs on my computer. I can use Hunter for both contact lookup and verification, or pair Apollo with Bouncer. AI drafting and provider lookups use external services and may cost credits.

It’s built with Python and FastAPI, with setup instructions for macOS and Windows. The code is available under MIT.

[repo link]

Which job board would you add next?

## Video description

A scheduled search finds a software internship at a fictional company. Apollo finds a recruiter and Hunter checks the work email. An applicant reviews a short draft based on a CV. The confirmation screen shows four approved messages distributed across two Gmail accounts.

## Rebuild the video

The optional Remotion project runs separately from the Python dashboard. With Node.js 22 and npm available, run these commands from the project root.

```sh
cd promo
npm ci
npm run studio
```

Edit [Launch.jsx](../promo/Launch.jsx) and run `npm run render` in that folder. Remotion may download a browser on first use. The result is a silent, 18-second 1080 × 1080 H.264 video at 30 fps in `promo/out/CareerCompanion.mp4`. Keep real contact details, account names, private logs and API credentials out of demos. See [Remotion licensing](https://www.remotion.dev/license) for the renderer’s terms.
