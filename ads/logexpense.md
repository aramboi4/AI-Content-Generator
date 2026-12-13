# LogExpense – product brief for ads

Source: github.com/aramboi4/expense-tracker-saas, read 2026-12-13 at commit d85ae31 (landing, About,
Plans & Perks, Try Our App and Guides pages, Privacy Policy, plan limits in backend/app/utils/subscription.py,
and CLAUDE.md).
Only claims listed here may be used in ads. Update this file when the product changes.

**Website:** logexpense.site (say it as "log expense dot site")
**One-liner:** Track money together, not alone.
**What it is:** A shared expense, loan, and budget tracker for families, roommates, and small teams who want one place to track money together.

## Target audience
Mainly the **Philippines**. The ad is written in natural, conversational Filipino (Taglish), the way people in
Metro Manila actually talk, never word-for-word translated English, and uses Filipino everyday situations, for example:
- Sweldo on the 15th and 30th (kinsenas/katapusan) and where it all went
- Paying back utang to relatives or friends, or lending to family
- Splitting the Meralco/water bill and rent with roommates or in a boarding house/bedspace
- Family budgets for groceries, tuition, and padala from an OFW family member
- Keeping track of GCash, Maya, bank and cash balances in one place (entered manually), including the cash in your wallet
- Credit card due dates and shared subscriptions (Netflix, Spotify, YouTube Premium)
- Amounts in pesos (₱)
Captions are in the same natural Taglish and should mix Filipino hashtags (e.g. #budgetingph,
#ipon, #pinoy, #moneytipsph) with global ones (e.g. #budgeting, #personalfinance).

## Privacy message (use when asked to include it)
Say it like: "Worried about privacy? Only you and your workspace members can see your data. Your account and
loan names are encrypted, and it never connects to your bank." Keep the meaning; wording may vary.
Never claim that all data, amounts, or everything entered is encrypted.

## Who it's for
- Families tracking household spending, groceries, rent, shared subscriptions
- Roommates splitting rent, bills, and groceries
- Small teams tracking shared expenses
- Anyone paying off a loan (including a family loan) or a credit card who wants reminders and a payment history

## Features (all available today)
- **Shared workspaces** with Admin and Collaborator roles; invite people by email. Everyone in a workspace sees the same numbers.
  Anyone, Collaborators included, can create their own workspace from the Create New card on Home (Admin of up to 5).
  A new workspace opens right away, with its timezone and currency already matching where you are (e.g. ₱ in the Philippines).
- **Easy start:** a "Get started" checklist at the top of a new workspace (for its Admin) walks you through setup step by
  step: watch the tutorials, add your accounts, add expense categories (e.g. Groceries, Medicine), log your first
  transaction, set your monthly budgets. Tick each step; the card goes away when it's done.
- **Cash on Hand:** a built-in Cash account type for the money in your wallet. "+ Add Cash on Hand" on the checklist: type
  how much cash you have and a "Cash on Hand" account is made for you. Banks, e-wallets, credit cards and
  subscriptions like Netflix are added the same way ("+ Add bank / e-wallet / other"); a starting balance can be zero.
- **Payments/Transactions:** log each payment ("+ Log New"); the history reads like a group chat, grouped by date, showing who logged each payment.
- **Loan tracking** with automatic due-date reminders and a full payment history. Loan status (Not Started, Active, Fully Paid) updates itself from payments.
- **Credit card bills** are tracked with the loans, with a reminder when a bill is created and when it's due.
- **Smart budgets** that auto-populate from your accounts and loans, so there's nothing to rebuild every month.
- **Monthly Summary** (dashboard): account balances with a total, subscriptions, living expenses, budget usage, and loans at a glance.
  Tap a figure to see the transactions behind it. (Credit accounts aren't added to the balance total, since that's money owed.)
- **Scheduled transactions:** set a payment once and it logs itself automatically, once, monthly, or yearly (visible only to the person who set it up).
- **Monthly statements:** a permanent snapshot of the month's summary, made automatically at the end of each month, viewable and downloadable as a PDF.
- **Notifications** for due payments (a loan or subscription due with no payment recorded), budget alerts when the monthly
  expense budget crosses 50%, 75%, 90% and 100%, and who just paid, in-app, by email, and as push notifications on your
  phone or browser. A daily reminder to log your payments.
- **Receipts & attachments (Plus and Pro):** snap or upload a receipt photo or PDF for any transaction or loan, compressed and stored privately.
- **Privacy:** only you and the members you invite to a workspace can see its data. It never connects to real bank or e-wallet accounts; everything is entered manually. Workspace, account, account-owner and loan names are encrypted in the database, so even someone with database access sees scrambled text. Attachments are stored privately, never at a public link.
  - **Daily backups:** all app data is backed up automatically every night to private storage, so records can be recovered
    if something goes wrong. (Backups are kept 4 days. Don't promise anything beyond "backed up every night".)
- **Record keeping only:** LogExpense never pays your bills, subscriptions or loans and never connects to your bank or
  e-wallet. You pay them yourself as usual, then log the payment so everyone's records stay up to date. Never imply the
  app pays, sends or moves money.
  - Amounts, dates and expense remarks are NOT encrypted (they're protected by login/workspace access). Never say "all your data is encrypted" or "everything you enter is encrypted".
- **Account security:** sign in with Google, optional 2-step verification with an authenticator app, and fingerprint or face sign-in in the Android app (it uses the phone's own biometric unlock, whichever is set up; the setting is called "Fingerprint Sign-in").
- **E-wallets and banks as accounts:** you can track GCash, Maya, bank and cash balances by entering them manually (no linking).
- **Currency:** each workspace has its own currency symbol (e.g. ₱).
- **Video tutorials** in English and Filipino in the app's Guides, plus written guides.
- **Dark mode:** switch between light and dark in Profile Settings.
- **Deleting an account keeps its history:** past transactions keep the deleted account's name.
- **Where it works:** any browser on a phone or computer (logexpense.site). On iPhone: open it in Safari and Add to Home Screen to get push reminders. Android app: on Google Play in Early Access (testers only for now).

## Plans
- **Free** (push this one): 1 admin + 2 collaborators per workspace, up to 3 custom account types and 3 custom transaction types, up to 3 active loans, and the full Monthly Summary.
- **Plus** (₱99/month) and **Pro** (₱199/month): more members (Plus: 2 admins + 5 collaborators; Pro: 3 admins + 15 collaborators), unlimited custom types and loans, receipt attachments (Plus 1 GB, Pro 2.5 GB storage), and CSV data import/export (Pro).
- **Free trial:** every account gets one free trial voucher: Plus for 1 month or Pro for 20 days. Nothing is charged, and the workspace goes back to Free automatically when it ends.
- Ads push the Free plan ("free to start"); the free trial may be mentioned as a bonus. Don't quote prices or ask people to pay.

## Not available yet (never claim these)
- iOS app in the App Store (coming soon; Safari Add to Home Screen works today)
- Android app for everyone: the Play Store app is in Early Access for testers only, so never say "download the app on Google Play" or "download the Android app"
- Paying for a plan online inside the app (GCash, Maya, cards): don't mention it
- SMS alerts (coming soon)
- Bank syncing (by design, it never links to banks)
- "Instant" or "real-time" balances: expense effects on balances apply after a 1-day edit window, so
  never say instant/real-time/live updates. "Everyone sees the same numbers" is fine.

## App look (for picking screens; never describe colours or layout in the narration)
Cream background, dark green buttons, dark navy serif headings, bottom tabs: Home, Accounts, Summary, Txns,
Loans. The real screenshots in ads/screens/ (mobile and desktop) are what the phone and laptop scenes show.

## Tone
Friendly, relatable, practical. Show a real everyday money problem (who paid the electric bill? did we pay the loan this month? where did the grocery money go?) and the app as the simple fix. No made-up statistics, reviews, or user counts.
