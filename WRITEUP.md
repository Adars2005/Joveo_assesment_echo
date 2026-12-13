# Talent Market Scout Agent — Write-up

*Adarsh · Live demo: https://where-is-capital.vercel.app · Code: https://github.com/Adars2005/Joveo_assesment_echo*

## What I built

At Joveo, every new hiring project starts with three simple questions. How tough is it to hire for this role? What salary should we offer? Which skills should the job post mention first?

Until now, people answered these by hand — searching job sites for hours and giving opinions. I built a small program that does this work automatically. You type a role and a place, for example "Data Analyst, Bangalore". It searches real job advertisements, counts what it finds, and gives you a short report: how many jobs are open, what they pay, which skills companies ask for most, and how hard the role will be to fill. Every number in the report comes from real ads the program saw — nothing is made up.

## How it works

The program works in steps, like an assembly line. It reads your request, checks whether it is clear enough, plans the search, fetches real job ads, cleans them (removes duplicates and wrong matches), counts them, and writes the report.

One simple rule shaped the whole design: **the AI understands language and writes sentences; plain maths does the counting.** The AI reads requests, asks follow-up questions when needed, decides what to search, and writes the report. But salaries, averages and percentages are calculated by ordinary code. This matters because an AI asked to "calculate the average salary" may invent a number; code that counts real ads cannot. The report step even double-checks the AI's numbers against the counted ones.

For job ads I used SerpApi (Google Jobs) as the main source, with a second SerpApi key and the Adzuna API as backups. The analysis is done in small batches of 60 ads, in parallel, so even very large searches stay fast. The program also remembers small preferences — like your currency — so you do not have to type them every time.

## The pause feature

Sometimes a request is vague. If I type "Engineer, Texas", do I mean a software engineer or a civil engineer? The whole state of Texas, or one city like Austin? Instead of guessing, the program stops, asks me 1 to 3 short questions, waits for my answers, and then continues from exactly where it stopped. Clear requests like "Data Analyst, Bangalore" skip this pause completely.

There is a second, smaller pause as well. If the search plan had to be made without the AI (for example, when the AI service was busy), the program shows me the plan first. I can approve it or change it before any searching begins.

## Problems I faced

This project taught me the most through its mistakes:

- **A location bug:** One version turned "Hyderabad (intern, Remote)" into the literal place name "Hyderabad (intern". The jobs website rejected every search, so intern searches showed zero results. I fixed it in three places and added tests so it cannot quietly come back.
- **Missing countries:** Google Jobs simply has no ads for New Zealand. Every search for Auckland returned nothing, whatever the job title. Instead of faking a report, the program now honestly says "no evidence found". (Adzuna does cover New Zealand and is wired in as backup.)
- **Wrong salary for a fancy job title:** My first report for "Forward Deployed Engineer, Hyderabad" showed salaries around ₹1.4–2.5 lakh. That was wrong — the ads behind it were generic IT support jobs, not real Forward Deployed Engineer roles. I added a filter so only ads whose titles truly match the role are counted. After the fix, the salary midpoint became ₹17.8 lakh, which matches the real market. The same filter now also keeps senior salaries out of intern searches.
- **Free limits:** The free AI service has a daily limit, and it runs out. So every step has a simple backup, and the report always says which method produced it.

## Trade-offs and what's next

I deliberately chose honesty over cleverness. Confidence levels follow fixed rules anyone can check: "High" means at least 50 ads support the finding, "Medium" means 15 to 49, and "Low" means fewer — and salary claims need enough ads showing pay, otherwise the report says the data is too thin. Each report ends with exactly one outlook — Favourable, Competitive, or Hard to fill — with a one-line reason based on the counts.

With more time, I would make the matching smarter (understanding meanings, not just words), support changing money between currencies, and store paused work in a proper database so it survives even when the server restarts. But the essentials are done: the full flow, the pauses, real job data, an honest report, a working website, and tests. That was the goal from day one.
