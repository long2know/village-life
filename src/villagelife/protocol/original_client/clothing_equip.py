"""Server-side equip/unequip using the original ARM client's RPC fields.
Startup: clothing[].villagerClothingId, clothingItemId, EquippedState.
GenericListener: villagerClothing.{id,villagerId,clothingItemId,equippedState}.
"""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from uuid import uuid4

EQUIP = 'ClientVillagerService/EquipClothingItem'
UNEQUIP = 'ClientVillagerService/UnequipClothingItem'
SERVICES = {EQUIP, UNEQUIP}


def number(value):
    if type(value) is not int or value < 0:
        raise ValueError('Invalid clothing identifier')
    return value


def actor(state, ident):
    found = [e for e in state.get('world', {}).get('entities', [])
             if e.get('templateType') == 'villager_type' and e.get('id') == ident]
    if len(found) != 1 or not isinstance(ident, str) or not ident:
        raise ValueError('Unknown villager for clothing')
    return found[0]


def material(defs, item):
    raw = str(defs.item('clothing_item', item)['materialType'])
    if int(raw) <= 0 or raw in {'7', '323', '325'}:
        raise ValueError('Invalid clothing material')
    defs.item('material_type', raw)
    return raw


def active_rows(person):
    return [r for r in person.get('clothing', [])
            if isinstance(r, dict) and str(r.get('EquippedState', r.get('equippedState', 0))) in {'1', 'true', 'True'}]


def row_id(row):
    return int(row['clothingItemId'])


def wire(person, row):
    return {'id': row.get('villagerClothingId', row.get('id', '')),
            'villagerId': person['id'], 'clothingItemId': row_id(row),
            'equippedState': 1}


def adjust(stock, key, delta):
    try:
        old = Decimal(str(stock.get(key, 0)))
    except InvalidOperation as exc:
        raise ValueError('Invalid clothing stock') from exc
    if not old.is_finite() or old < 0 or old + delta < 0:
        raise ValueError('Not enough clothing in stock')
    stock[key] = float(old + delta)


def apply(defs, inventory, state, service, data):
    if service not in SERVICES:
        raise ValueError('Unknown clothing service')
    person = actor(state, data.get('villagerId'))
    rows = deepcopy(active_rows(person))
    stock = dict(state['inventory'])
    result_row = None
    if service == EQUIP:
        item, set_id = number(data.get('clothingItemId')), number(data.get('clothingSetId'))
        defs.item('clothing_set', set_id)
        members = {int(r['clothingItem']) for r in defs.rows('clothing_set_item')
                   if str(r['clothingSet']) == str(set_id)}
        if item not in members:
            raise ValueError('Clothing item does not belong to selected set')
        key = material(defs, item)
        result_row = next((r for r in rows if row_id(r) == item), None)
        if result_row is None:
            if len(rows) >= 30:
                raise ValueError('Native clothing limit reached')
            # BuyClothing V1 grants one unit per distinct material. If several
            # parts share that material, one unit equips all of those parts
            # on this villager, and is returned only after the last is removed.
            if key not in {material(defs, row_id(r)) for r in rows}:
                adjust(stock, key, -1)
            result_row = {'villagerClothingId': 'Clothing_' + uuid4().hex,
                          'clothingItemId': item, 'EquippedState': 1}
            rows.append(result_row)
    else:
        ids = data.get('clothingItemIds')
        if not isinstance(ids, list) or len(ids) > 30:
            raise ValueError('Invalid clothing removal list')
        ids = {number(i) for i in ids}
        removed = [r for r in rows if row_id(r) in ids]
        rows = [r for r in rows if row_id(r) not in ids]
        still_held = {material(defs, row_id(r)) for r in rows}
        for key in {material(defs, row_id(r)) for r in removed} - still_held:
            adjust(stock, key, 1)
    # Validate response before publishing either the stock or the appearance.
    projected = dict(state, inventory=stock)
    response = {'inventory': inventory.list_items(projected)}
    if result_row is not None:
        response['villagerClothing'] = wire(person, result_row)
    if rows != person.get('clothing', []) or stock != state['inventory']:
        person['clothing'] = rows
        state['inventory'] = stock
        state['revision'] = int(state.get('revision', 0)) + 1
    return response


def replay(defs, inventory, state, service, data):
    """Replayed operation must never restore stale stock or a removed garment."""
    person = actor(state, data.get('villagerId'))
    response = {'inventory': inventory.list_items(state)}
    if service == EQUIP:
        row = next((r for r in active_rows(person)
                    if row_id(r) == data.get('clothingItemId')), None)
        if row is not None:
            response['villagerClothing'] = wire(person, row)
    return response
