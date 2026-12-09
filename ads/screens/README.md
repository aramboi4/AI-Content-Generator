# App screens for the ads

Phone scenes in the Saturday ad show one of these at random on the phone a person holds.

- `mobile/`: phone screenshots, added by hand. Use full phone-shaped shots without the phone's status bar or
  navigation buttons, and only demo data (no real names or amounts).
  - Files with `landing-page` in the name are the logexpense.site landing page. Each ad run takes fresh
    screenshots of the live site; these are used only if the site can't be loaded. Refresh them with
    `python -m acg screens`.
  - All other files are screens from inside the app.
- `desktop/`: desktop screenshots. Not used by the ads yet (ad scenes only show phones).
