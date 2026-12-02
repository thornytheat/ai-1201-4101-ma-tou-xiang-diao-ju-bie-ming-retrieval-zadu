from collections import Counter

from ..contracts import LiftEnvelope, Rejected, decode, encode, finite
from ..equipment_editions.index_storage import (
    latest_gear_release, load_gear_policy, receipt_line_rows, record_receipt_line,
    redeemed_lines, row_at_release, save_receipt, save_receipt_line_redemption,
    save_redemption_operation,
)
from ..fitter_vocabulary.contracts import LiftEnvelopeQuery
from ..iso_clearance.conditions import check_gear_eligibility
from .contracts import actor_is_verifier, changed_fields, credential_view

COLLECTED = 'collected'
RESIGN_REQUIRED = 'resign-required'
HELD = 'held'
REVOKED = 'revoked'
NOT_IN_CATALOG = 'not-in-catalog'
PARTIAL = 'partially-collected'


def receipt_context(statement, lift_envelope):
    options = lift_envelope.options
    minimum = statement.get('requested_working_load')
    profile = options.get('profile')
    return {
        'area': statement.get('site', ''),
        'profile': profile if isinstance(profile, str) else None,
        'minimum': float(minimum) if minimum is not None else 0.0,
        'issued_at': lift_envelope.gear_as_of,
    }


def record_receipt(store, statement, edition, lift_envelope):
    """Persist the issued slip so a warehouse keeper can redeem it later.

    Lines are keyed by the fitting's stable identifier and stored with the
    credential that was in force at issue.  Neither the free-text query nor any
    alias expansion is a lookup key, so a later vocabulary change cannot make
    the original slip unrecognisable.
    """
    receipt = statement.get('receipt')
    items = statement.get('items')
    if not isinstance(receipt, str) or not isinstance(items, list):
        return
    context = receipt_context(statement, lift_envelope)
    save_receipt(store, receipt, edition, context['issued_at'], context)
    for item in items:
        key = item.get('terminal_yard')
        if not isinstance(key, str):
            continue
        row = row_at_release(store, edition, key)
        if row is None:
            continue
        record_receipt_line(store, receipt, edition, context['issued_at'], key, item, credential_view(row))


def _redemption_query(context, request, actor):
    options = {}
    area = context.get('area')
    if isinstance(area, str) and area:
        options['quay'] = area
    profile = context.get('profile')
    if isinstance(profile, str) and profile:
        options['profile'] = profile
    minimum = context.get('minimum') or 0
    if minimum:
        options['minimum'] = minimum
    lift_envelope = LiftEnvelope('', request.gear_as_of, actor, request.operation_id, 1, options)
    return LiftEnvelopeQuery(lift_envelope, (), area if isinstance(area, str) else '',
                            finite(minimum, 'minimum', maximum=100_000), frozenset())


def _assess_line(store, key, stored_credential, context, request, actor, gear_rules, head):
    if store.execute('SELECT 1 FROM blocked_objects WHERE object_key=?', (key,)).fetchone():
        return {'terminal_yard': key, 'outcome': REVOKED, 'reason': 'permanent-revocation'}
    current = row_at_release(store, head, key)
    if current is None:
        return {'terminal_yard': key, 'outcome': NOT_IN_CATALOG, 'reason': 'record-absent'}
    current_credential = credential_view(current)
    changed = changed_fields(stored_credential, current_credential)
    verdict = check_gear_eligibility(current, _redemption_query(context, request, actor), gear_rules)
    # A box-type change is what makes an old assembly credential "only fit
    # another box", so that line alone must be re-signed.  Everything else is
    # adjudicated on its merits below.
    if 'profiles' in changed or verdict.code == 'incompatible-profile':
        return {'terminal_yard': key, 'outcome': RESIGN_REQUIRED, 'reason': 'box-type-changed',
                'changed_fields': list(changed), 'row_version': current.get('_revision')}
    if verdict.code:
        return {'terminal_yard': key, 'outcome': HELD, 'reason': verdict.code,
                'changed_fields': list(changed), 'row_version': current.get('_revision')}
    return {
        'terminal_yard': key,
        'outcome': COLLECTED,
        'quantity': verdict.quantity,
        'pickup_area': current.get('area'),
        'row_version': current.get('_revision'),
        'credential': 're-signed' if changed else 'original',
        'changed_fields': list(changed),
        'redeemed_at': request.gear_as_of,
    }


def _target_lines(store, receipt, request):
    lines = receipt_line_rows(store, receipt)
    if not lines:
        raise Rejected('receipt-has-no-line', 'the receipt carries no redeemable fitting', 409)
    if request.terminal_yard is None:
        return lines
    targeted = [line for line in lines if line[0] == request.terminal_yard]
    if not targeted:
        raise Rejected('unknown-receipt-line', 'the receipt does not cover this fitting', 404)
    return targeted


def _state(outcomes):
    states = {outcome['outcome'] for outcome in outcomes}
    if len(states) == 1:
        return states.pop()
    if COLLECTED in states:
        return PARTIAL
    if RESIGN_REQUIRED in states:
        return RESIGN_REQUIRED
    return HELD


def redeem_receipt(store, request, actor):
    head = latest_gear_release(store)
    if not head:
        raise Rejected('catalog-empty', 'No changes have been published yet', 503)
    gear_rules = load_gear_policy(store, head)
    # The handling desk can look fittings up but may not certify a pickup; the
    # refusal is decided from the verified token before the slip is read.
    if not actor_is_verifier(actor, gear_rules):
        raise Rejected('receipt-verification-forbidden', 'this desk may not verify a pickup receipt', 403)

    command = encode(['redeem', request.receipt, request.terminal_yard])
    operation = request.operation_id
    replayed = store.execute('SELECT content,outcome FROM redemption_ops WHERE operation=?', (operation,)).fetchone()
    if replayed is not None:
        if replayed[0] != command:
            raise Rejected('operation-id-in-use', 'The operation token cannot be reused for another pickup', 409)
        return decode(replayed[1])

    receipt = store.execute('SELECT edition,issued_at,context FROM receipts WHERE receipt=?', (request.receipt,)).fetchone()
    if receipt is None:
        raise Rejected('unknown-receipt', 'no issued receipt matches this identifier', 404)
    context = decode(receipt[2])
    lines = _target_lines(store, request.receipt, request)
    already = redeemed_lines(store, request.receipt)

    outcomes = []
    effect = 'applied'
    for key, _edition, _issued_at, _item, credential in lines:
        if key in already:
            # The line already took effect.  A retry that reuses the operation
            # token is caught above and replayed; a fresh attempt to hand out
            # the same fitting again is refused, so the slip acts only once.
            if request.terminal_yard is not None:
                raise Rejected('receipt-line-consumed', 'this fitting was already picked up under the receipt', 409)
            outcomes.append(already[key])
            continue
        outcome = _assess_line(store, key, decode(credential), context, request, actor, gear_rules, head)
        if outcome['outcome'] == COLLECTED:
            save_receipt_line_redemption(store, request.receipt, key, operation, actor.owner_key, outcome)
        outcomes.append(outcome)
    if all(key in already for key, *_ in lines):
        effect = 'replayed'
    response = _response(request.receipt, request, head, outcomes, effect)
    save_redemption_operation(store, operation, command, response)
    return response


def _response(receipt, request, head, outcomes, effect):
    resign_scope = sorted(outcome['terminal_yard'] for outcome in outcomes if outcome['outcome'] == RESIGN_REQUIRED)
    honored_original = sorted(outcome['terminal_yard'] for outcome in outcomes
                              if outcome['outcome'] == COLLECTED and outcome.get('credential') == 'original')
    return {
        'receipt': receipt,
        'state': _state(outcomes),
        'release': head,
        'live_release': head,
        'at': request.gear_as_of,
        'operation_id': request.operation_id,
        'effect': effect,
        'lines': outcomes,
        'resign_scope': resign_scope,
        'honored_original_credential': honored_original,
        'line_counts': dict(sorted(Counter(outcome['outcome'] for outcome in outcomes).items())),
    }
