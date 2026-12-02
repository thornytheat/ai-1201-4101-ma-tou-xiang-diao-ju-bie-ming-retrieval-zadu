from tests.fixtures_local import CatalogCase
from quay_fittings.contracts import IsoSpareReader, Rejected
from quay_fittings.portal import IsoSpareDesk


class TestReceiptRedemption(CatalogCase):
    def setUp(self):
        super().setUp()
        self.keeper = IsoSpareReader('warehouse-keeper', ('storekeeper',))
        self.issued = self.perform(request_id='issue-slip')
        self.line = self.issued['items'][0]['terminal_yard']

    def redeem(self, **changes):
        body = {'receipt': self.issued['receipt'], 'at': self.gear_as_of + 30, 'request_id': 'verify-1'}
        return self.portal.redeem(body | changes, self.keeper)

    def test_keeper_gets_the_line_result_from_the_presented_receipt(self):
        result = self.redeem(terminal_yard=self.line)
        self.assertEqual(result['state'], 'collected')
        self.assertEqual([entry['terminal_yard'] for entry in result['lines']], [self.line])
        entry = result['lines'][0]
        self.assertEqual(entry['outcome'], 'collected')
        self.assertEqual(entry['credential'], 'original')
        self.assertGreater(entry['quantity'], 0)

    def test_handling_desk_without_verification_role_is_refused(self):
        with self.assertRaises(Rejected) as fault:
            self.portal.redeem({'receipt': self.issued['receipt'], 'terminal_yard': self.line,
                                'at': self.gear_as_of + 30, 'request_id': 'desk-try'}, self.reader)
        self.assertEqual((fault.exception.code, fault.exception.status),
                         ('receipt-verification-forbidden', 403))

    def test_permanent_revocation_wins_over_catalog_rollback(self):
        self.amend_gear(ban=['qx-e40'])
        self.portal.gear_registry.rollback({'base': 2, 'to': 1, 'operation_id': 'undo-ban'})
        result = self.redeem(terminal_yard='qx-e40')
        self.assertEqual(result['lines'][0]['outcome'], 'revoked')
        self.assertEqual(result['lines'][0]['reason'], 'permanent-revocation')

    def test_retry_after_interruption_has_effect_once(self):
        first = self.redeem(terminal_yard=self.line, request_id='interrupted')
        second = self.redeem(terminal_yard=self.line, request_id='interrupted')
        self.assertEqual(first, second)
        self.assertEqual(second['effect'], 'applied')
        with self.assertRaises(Rejected) as fault:
            self.redeem(terminal_yard=self.line, request_id='after-restart')
        self.assertEqual(fault.exception.code, 'receipt-line-consumed')

    def test_operation_token_cannot_verify_another_line(self):
        self.redeem(terminal_yard=self.line, request_id='one-shot')
        with self.assertRaises(Rejected) as fault:
            self.redeem(terminal_yard=self.issued['items'][1]['terminal_yard'], request_id='one-shot')
        self.assertEqual(fault.exception.code, 'operation-id-in-use')

    def test_dictionary_change_does_not_invalidate_the_original_slip(self):
        original = self.request['query']
        self.amend_gear(gear_rules={'lift_envelope_aliases': {original: 'zebra-test-obsolete'}})
        result = self.redeem(terminal_yard=self.line)
        self.assertEqual(result['lines'][0]['outcome'], 'collected')

    def test_box_type_change_requires_a_resign_for_only_that_line(self):
        self.amend_gear(upsert=[self.first | {'profiles': ['iso-20']}])
        result = self.redeem()
        outcomes = {entry['terminal_yard']: entry for entry in result['lines']}
        self.assertEqual(outcomes[self.line]['outcome'], 'resign-required')
        self.assertEqual(result['resign_scope'], [self.line])
        untouched = [key for key in outcomes if key != self.line]
        self.assertTrue(untouched)
        self.assertTrue(all(outcomes[key]['outcome'] == 'collected' for key in untouched))

    def test_work_condition_change_is_honored_with_a_resigned_credential(self):
        self.amend_gear(upsert=[self.first | {'downtime_minutes': 22.0}])
        entry = self.redeem(terminal_yard=self.line)['lines'][0]
        self.assertEqual(entry['outcome'], 'collected')
        self.assertEqual(entry['credential'], 're-signed')
        self.assertIn('downtime_minutes', entry['changed_fields'])

    def test_full_slip_can_be_presented_without_naming_a_line(self):
        result = self.redeem()
        self.assertEqual(sorted(entry['terminal_yard'] for entry in result['lines']),
                         sorted(item['terminal_yard'] for item in self.issued['items']))
        self.assertEqual(result['state'], 'collected')

    def test_unknown_receipt_and_unknown_line_are_distinguished(self):
        with self.assertRaises(Rejected) as fault:
            self.portal.redeem({'receipt': 'missing-receipt', 'at': self.gear_as_of,
                                'request_id': 'unknown'}, self.keeper)
        self.assertEqual(fault.exception.code, 'unknown-receipt')
        with self.assertRaises(Rejected) as fault:
            self.redeem(terminal_yard='qx-w20')
        self.assertEqual(fault.exception.code, 'unknown-receipt-line')

    def test_removed_line_is_not_collectable_but_others_still_are(self):
        self.amend_gear(remove=['qx-e40'])
        result = self.redeem()
        outcomes = {entry['terminal_yard']: entry['outcome'] for entry in result['lines']}
        self.assertEqual(outcomes['qx-e40'], 'not-in-catalog')
        self.assertEqual(outcomes[self.line], 'collected')

    def test_receipt_survives_a_new_process(self):
        self.redeem(terminal_yard=self.line, request_id='before-restart')
        reopened = IsoSpareDesk(self.path)
        result = reopened.redeem({'receipt': self.issued['receipt'], 'at': self.gear_as_of + 30,
                                  'request_id': 'after-restart'}, self.keeper)
        self.assertEqual(result['state'], 'collected')
