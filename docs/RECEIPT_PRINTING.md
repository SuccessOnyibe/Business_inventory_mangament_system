# Supermarket-style receipts

FESTY AGRIC SERVICES receipts use a monochrome FA mark, the business name,
Old Lagos-Asaba Road, and 07033601647 / 08131167925. The branch, cashier,
receipt reference and date/time in Africa/Lagos identify each transaction.

Items show quantity, product/unit, actual selling price and line amount. Prices
in the item grid are in NGN. Totals, payment method and a thank-you footer follow.
A CODE128 barcode encodes the confirmed receipt reference; it is not a product
barcode and does not add a receipt-search workflow to the product scanner.
No refund policy, tax rate, amount tendered or change is invented.

## Sample previews

These PDFs use synthetic items and are marked SAMPLE; no sale was recorded:

- [58 mm sample](receipt-samples/SAMPLE-58mm.pdf)
- [80 mm sample](receipt-samples/SAMPLE-80mm.pdf)

## Printing

After a sale, choose **Printer paper** beside the receipt preview, then Print.
The device remembers 58 mm or 80 mm in local browser preferences. Choose the
same paper size in the printer dialog, use normal/100% scaling, and disable
browser headers/footers. Actual paper selection and cutting are controlled by
the printer driver or Android print service. The browser's existing print action
is retained; this does not install a device-specific printer SDK.

58 mm is the default for a small handheld printer. Product names occupy their
own line on this narrow roll so bulk-sale amounts remain readable. 80 mm uses
the familiar Qty / Item / Price / Amount columns. Long names wrap rather than
being cut off. Printing is monochrome and uses small roll-friendly margins.
A physical test print is still needed to confirm the device's paper and driver.

## Financial details remain accurate

Credit invoices retain their original sale amount, outstanding balance and due
date. Repayment/reversal receipts identify the collected/reversed amount.
Refunds, debt reductions and correction history remain visible. Offline receipts
remain marked PROVISIONAL / AWAITING SYNC and do not receive a confirmed-receipt
barcode. No prices, quantities, database records or transaction rules are changed
by this presentation update.

The barcode generator is vendored locally (JsBarcode CODE128 3.12.1, MIT) with
its license and checksum in frontend/vendor. It is available offline; no runtime
CDN requests are needed. SVG colors are presentation attributes compatible with
the existing strict Content Security Policy, which is unchanged.

## Validation

Run `powershell -ExecutionPolicy Bypass -File backend/tests/run_ui_checks.ps1 -Suite receipts`.
This uses synthetic receipts and a disposable local database, saves PDFs and
screenshots for both sizes, decodes the actual barcode pixels, checks print
geometry and a bulk-sale amount, and covers escaped customer text, credit,
provisional and repayment layouts. No financial requests are submitted by this
receipt-specific suite. Existing smoke and offline suites cover integration.
The public offline shell version is festy-shell-7 and caches 12 assets.
