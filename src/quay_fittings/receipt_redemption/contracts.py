from dataclasses import dataclass

from ..contracts import Rejected, identifier, integer, object_value, words

DEFAULT_VERIFIER_ROLES = ('storekeeper',)

# Fields that decide whether an issued assembly credential still fits the
# fitting as it now stands.  Cosmetic fields (names, search terms, walk
# distance, desk, dispatch priority ...) are deliberately absent: editing them
# must not force a re-sign for a crew that is already at the gate.
CREDENTIAL_FIELDS = (
    'area', 'profiles', 'rating', 'measurement_unit', 'design_load_tonnes',
    'transverse_clearance_mm', 'safety_margin_pct', 'downtime_minutes',
    'certified', 'plant_status', 'iso_spare_live_from', 'iso_spare_live_until',
    'certificate_until', 'checkpoints',
)


@dataclass(frozen=True)
class RedemptionRequest:
    receipt: str
    gear_as_of: int
    operation_id: str
    terminal_yard: str | None = None

    @classmethod
    def from_body(cls, gear_request_body):
        data = object_value(gear_request_body, 'redemption')
        unknown = data.keys() - {'receipt', 'terminal_yard', 'at', 'request_id'}
        if unknown:
            raise Rejected('unknown-fields', 'unsupported redemption fields: ' + ', '.join(sorted(unknown)))
        if 'receipt' not in data:
            raise Rejected('invalid-identifier', 'receipt must be a stable identifier')
        if 'at' not in data:
            raise Rejected('invalid-integer', 'at must be an integer in [0, 4102444800]')
        if 'request_id' not in data:
            raise Rejected('invalid-identifier', 'request_id must be a stable identifier')
        delivered = data.get('terminal_yard')
        if delivered is not None:
            delivered = identifier(delivered, 'terminal_yard')
        return cls(identifier(data['receipt'], 'receipt'), integer(data['at'], 'at'),
                   identifier(data['request_id'], 'request_id'), delivered)


def credential_view(row):
    return {field: row.get(field) for field in CREDENTIAL_FIELDS}


def changed_fields(previous, current):
    return tuple(field for field in CREDENTIAL_FIELDS if previous.get(field) != current.get(field))


def verifier_roles(gear_rules):
    configured = gear_rules.get('receipt_verifier_roles')
    if configured is None:
        return frozenset(DEFAULT_VERIFIER_ROLES)
    return frozenset(word.casefold() for word in words(configured, 'receipt_verifier_roles'))


def actor_is_verifier(actor, gear_rules):
    if actor.administrator:
        return True
    held = {role.casefold() for role in actor.roles}
    return bool(held & verifier_roles(gear_rules))


def review_verifier_roles(gear_rules):
    if 'receipt_verifier_roles' not in gear_rules:
        return
    roles = words(gear_rules['receipt_verifier_roles'], 'receipt_verifier_roles')
    if not roles:
        raise Rejected('invalid-verifier-roles', 'receipt_verifier_roles cannot be empty')
    normalized = [role.casefold() for role in roles]
    if len(set(normalized)) != len(normalized):
        raise Rejected('invalid-verifier-roles', 'receipt verifier roles must be distinct after normalization')
