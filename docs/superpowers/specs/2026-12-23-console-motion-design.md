# Motion in the console

## Why

The owner wants the new console to feel modern, micro-animated and animated. Today it is still: four elements
have a transition, dialogs and menus appear at once, and loading is the word "Loading".

## Goals

- Every screen gets motion from the shared building blocks, without a change to its layout or colours.
- A few larger animations where they say something: arriving on a page, signing in, a deployment in progress.
- Nothing gets slower to use. Motion never delays a click or hides content that is ready.

## Not in this change

- New colours, shadows, cards or layouts (a visual refresh can follow on top of this).
- A JavaScript animation library. CSS, `tw-animate-css` (installed, unused) and the browser's own `animate()`.

## Would make it a failure

- Motion for people who asked their system for less. The rule in `globals.css` stays, and a test covers it.
- Layout that jumps when a placeholder is replaced by content.
- Flaky browser tests because something is still moving.

## Approaches

1. **Motion in the shared building blocks, plus a few larger animations (chosen).** One place per effect, so
   every screen follows.
2. Motion plus a visual refresh. Several times the work and needs mockups; it can build on 1 later.
3. Only the sign-in and account pages. The rest of the console would stay still.

## What moves

Small (120 to 200 ms, ease-out):

- Buttons, links, inputs, rows: colour and border ease; buttons press in slightly.
- Dialogs and the "shown once" box fade and scale in, their backdrop fades. Menus drop in from their button.
- Toasts slide in. Switches already slide.
- The mark under the current tab and the fill behind the current menu item slide to the new one.
- A copy button shows a tick for a moment.

Larger (250 to 400 ms):

- A page's content fades and rises a little when you arrive.
- Lists of projects, domains and deployments arrive row after row, the first eight only.
- Loading: shimmering placeholders shaped like what comes, in place of "Loading".
- A deployment that is building or starting has a pulsing dot, and the newest bar in the version band grows in.
- Sign-in, registering, invitation and waiting pages: the Tetra mark draws itself once, then the form rises in.
  The waiting page's mark keeps a slow pulse.
- Figures on Platform admin count up once. On Usage the bars grow in instead, because its figures are sentences
  such as "5 of 10".

## Rules

- Durations and easings are tokens in `globals.css`, used by name.
- Only `opacity` and `transform` animate, so nothing reflows. The one exception is the stroke of the mark on the
  sign-in pages.
- Placeholders have the size of what replaces them.
- Browser tests run with reduced motion, except one test that checks motion is on by default.

## Left to the builder

Exact timings, which lists get the row-after-row arrival, and how the placeholders are drawn.

## Decided while building

- No view transitions. They are still experimental in Next.js, and the version of React that the unit tests load
  doesn't have them. The marker slides with a small script (`SlideMark`), and pages fade in with CSS.
- The sign-in pages got the Tetra mark above their heading, which they didn't have.
- No placeholder for a whole page. A page keeps showing until the next one is ready, and the link that was clicked
  pulses meanwhile. Placeholders stand in for the parts that load on their own: plugin cards, logs and a job's runs.
