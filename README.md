# long-horizon-tasks

Three tasks I made to test coding agents on long, boring, very real work.

All three have the same setup. A company has an old nightly batch program it's been running for years. Nobody has the source. The docs say what the rules are but not the numbers. The agent has to rewrite it. It gets three hours, 120 nights of sample input, and the old program's reports. Then its version runs next to the old one on new data, and the numbers have to match, line by line.

- **billing-cutover**: cloud billing
- **stock-payables-cutover**: warehouse stock and supplier accounts
- **storage-rent-cutover**: self-storage rent

I gave each one to Claude Sonnet 5.5 three times. It passed 2 out of 9.

It didn't trip on anything hard. It tripped on accounting trivia. When a customer pays up and their account gets switched back on, the reactivation fee goes on the next bill, not today's. Sonnet kept putting it on today's. And when a late fee rounds down to exactly zero, the old program settles that statement the same day. Sonnet left it open. You only hit either of these after months of payments, which is pretty much how real legacy systems get you too.

## Running one

```
harbor run -p billing-cutover -a claude-code -m <model>
```

Each task has a reference solution in `solution/` that scores 1. The side-by-side check is in `tests/`.
