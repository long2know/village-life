"""Original BuyClothing RPC: buy one authored clothing set, transactionally."""
from collections import Counter
from decimal import Decimal, InvalidOperation
from .inventory import spend_gems

SERVICE = 'ClientMaterialService/BuyClothing'


def buy_clothing(economy, state, data, receipt):
    set_id = data.get('clothingSetId')
    if type(set_id) is not int or set_id < 0:
        raise ValueError('Valid clothingSetId required')
    if not receipt:
        raise ValueError('Purchase receipt required')
    defs = economy.defs
    definition = defs.item('clothing_set', set_id)
    cost = int(definition['gemCost'])
    if cost <= 0 or str(definition.get('hidden', '0')) not in ('0', 'false', 'False'):
        raise ValueError('Clothing set not available for gem purchase')
    # Native shop counts the minimum inventory quantity across all set members.
    # A primary material is a catalog/icon entry, not an additional garment.
    members = {str(row['clothingItem']) for row in defs.rows('clothing_set_item')
               if str(row['clothingSet']) == str(set_id)}
    if not members:
        raise ValueError('Clothing set has no authored garments')
    quantities = Counter()
    for member in sorted(members, key=int):
        item = defs.item('clothing_item', member)
        material = str(item['materialType'])
        if int(material) <= 0 or material in {'7', '323', '325'}:
            raise ValueError('Invalid clothing material')
        defs.item('material_type', material)
        # Distinct clothing entries can share one material. The native stock
        # check uses that material once, so grant one copy of each unique key.
        quantities[material] = 1
    request = {'clothingSetId': set_id, 'gemsSpent': cost}
    receipts = state.get('clothingPurchaseReceipts', {})
    if receipt in receipts:
        if receipts[receipt] != request:
            raise ValueError('Purchase receipt reused with different content')
        return {'inventory': economy.inventory.list_items(state)}
    # Build and validate the response before replacing any live inventory.
    proposed = dict(state)
    proposed['inventory'] = dict(state['inventory'])
    proposed['clothingPurchaseReceipts'] = dict(receipts)
    spend_gems(proposed, cost)
    for material, amount in quantities.items():
        try:
            previous = Decimal(str(proposed['inventory'].get(material, 0)))
        except InvalidOperation as exc:
            raise ValueError('Invalid clothing stock') from exc
        if not previous.is_finite() or previous < 0:
            raise ValueError('Invalid clothing stock')
        proposed['inventory'][material] = float(previous + amount)
    proposed['clothingPurchaseReceipts'][receipt] = request
    proposed['revision'] = int(state.get('revision', 0)) + 1
    response = {'inventory': economy.inventory.list_items(proposed)}
    state.update(proposed)
    return response
