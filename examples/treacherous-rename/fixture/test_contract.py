"""The oracle. Written before the change and not edited during the run.

Every path through the discount API is exercised; the checkout path passes the
old keyword to its own function, which forwards it to `apply_discount`.
"""

import unittest

from checkout import checkout_total
from invoices import invoice_total
from pricing import apply_discount
from reports import report_total


class Contract(unittest.TestCase):
    def test_pricing_positional(self):
        self.assertEqual(apply_discount(100, 10), 90.0)

    def test_out_of_range_is_refused(self):
        with self.assertRaises(ValueError):
            apply_discount(100, 101)

    def test_checkout_keyword(self):
        self.assertEqual(checkout_total([10, 20], pct=10), 27.0)

    def test_invoice_keyword(self):
        self.assertEqual(invoice_total(100), 90.0)

    def test_report_positional(self):
        self.assertEqual(report_total(100), 95.0)


if __name__ == "__main__":
    unittest.main()
