# App screens for the ads

App scenes in the Saturday ad put a real app page onto the phone or laptop screen in the picture. The page is
the one the scene's line talks about (a line about logging a payment shows the transactions page, a loan
line shows the loans page, and so on).

- `mobile/`: phone screenshots, used when the scene shows a phone.
- `desktop/`: the same pages in a desktop browser, used when the scene shows a laptop.

**File names say which page it is.** The leading number and a trailing `-desktop` are ignored, so
`05-payments-transactions.png` and `05-payments-transactions-desktop.png` are both the page
`payments-transactions`. Name a new screenshot after what it shows, in both folders.

Files with `landing-page` in the name are the logexpense.site landing page. Each ad run takes a fresh phone
screenshot of the live site; the saved one is used only if the site can't be loaded (refresh it with
`python -m acg screens`).

Use full screenshots without the phone's status bar or navigation buttons, and only demo data (no real names
or amounts).
