# Overview

WhatTheBook turns a folder of photos of physical books into an Excel catalogue. For every book it records author, title, year, quantity and up to three used-copy prices. Each price cell links to a screenshot on Google Drive of the seller's page showing that price, so a person can click any price and check it.

**Correct, traceable rows matter more than filled ones.** An empty cell with a note is better than a price for the wrong edition.

## Inputs and outputs

| | |
|---|---|
| Input | A folder of JPEG photos: front covers, title pages and spines. Several photos may show one book; one photo may show a multi-volume set. |
| Output | `output/catalogue-<date>.xlsx` in the layout of the reference workbook (`.local/assets/examples/Clark.xlsx`, not committed), plus screenshots uploaded to a Drive folder shared with the user. |
| Working state | `work/` (SQLite cache, raw HTML/JSON, normalised photos, screenshots). Git-ignored. |

## Scope

- **MVP:** the local batch pipeline. It runs on hundreds of photos over several days and is resumable at every stage.
- **Not in scope:** the librarian web app (log in, photograph a book, get prices in real time). It is optional future work. Core logic lives in importable modules with no CLI or browser assumptions in the data model, so a web app could reuse it later. Nothing is built for it now.

## Key rules (from the owner's notes)

- Fields: author, title, **year** (important), quantity (default 1), up to 3 prices.
- Prices are for **used** copies, favouring the lower price. No Kindle, e-book or audiobook offers.
- Sites: AbeBooks, Amazon, eBay, World of Books, ThriftBooks. Aim for 3 per book.
- A screenshot must clearly show the site, the title, the price and ideally the cover. No ads, captchas, cookie banners or popups.
- Screenshot names follow the pattern `Christmas_Staycation-Amazon-1.jpg`.
- Stack: Python, SeleniumBase, Google Drive API, openpyxl.

See [decisions.md](decisions.md) for every design choice and the owner's answers.
