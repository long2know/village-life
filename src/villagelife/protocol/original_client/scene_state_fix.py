"""Wire-only restoration of the fire animation on scene creation.

The original ARM FireHandler transitions an unlit render object into the
burning frame once the original start time plus the lighting duration has
passed. WorldModelUpdate otherwise initializes the animation progress to zero
while reading isBurning=1, skipping that visual transition. Only scene copies
are changed; StartFire/OilFire responses and the persistent state are not.
"""
def project_fire_scene(entities, at):
    for entity in entities:
        if entity.get('templateType') != 'fire_type':
            continue
        if entity.get('isBurning') not in (1, True):
            continue
        try:
            start = int(entity.get('startsAt', 0))
            end = int(entity.get('endsAt', 0))
        except (ValueError, TypeError, OverflowError):
            continue
        if 0 < start <= at < end:
            # Let the original scene handler rebuild its flame from the
            # original timestamps; never extend duration or grant fuel.
            entity['isBurning'] = 0
