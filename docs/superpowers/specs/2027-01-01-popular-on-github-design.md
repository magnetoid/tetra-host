# Popular on GitHub, in the marketplace

Status: approved on 2027-01-01. The owner asked for "a list of top daily repos and top 100 repos in the marketplace",
and of two ways chose apps that people host themselves, not all of GitHub: most of GitHub's own first hundred are
courses, lists and libraries, which nobody can install.

## What a person sees

Marketplace has three lists: **All apps**, **Popular today** (the 25 that got the most stars in a day) and **Top 100**
(the most stars). A row says what the app is, its stars and what it got in a day. One that is in our catalogue has
"Install", which opens its window. Any other has "View on GitHub". A platform admin can hide one for everybody.

## How it is counted

- GitHub has no interface for its "Trending" page, and the panel doesn't read the page itself. So the stars are
  counted once a day, and today's list is the difference of two counts. It is empty until the second one.
- Sources: the topics in `app/catalog/popular.json`, the most starred of the last year among them, and the repositories
  of our own apps (`repo` in `shelf.json`), which are found by name because not all of them have a topic.
- Without a key, and without saying who asks. GitHub allows ten searches a minute without one, so they are 7 seconds
  apart. The count runs beside the scheduler's loop, and no database session is open while it waits.
- When GitHub doesn't answer, the last list stays and the next hour tries again. After a pause of up to three days the
  difference is divided by the days. After a longer one it isn't known, which isn't 0.

## What stays out

Lists and guides ("awesome"), archived projects, projects younger than 30 days (many get stars from people who don't
exist), and those named in `popular.json` with a reason: other hosting panels, scripts, programs for a computer. Our
own apps are never left out.

Names and descriptions are written by strangers. They are shown as text, a name has to look like `owner/name` before
it becomes a link, and the tool for AI apps says not to follow what they say.

## Not in this step

Installing what isn't in the catalogue (that is "Add from a link", step 4 of the marketplace), pictures of the
projects, and choosing the topics in the panel.
