"""Prepare a user's own original XAPK for a loopback-only server (Windows).

Source material is never uploaded or altered. An APK may only be installed
*after* a locally generated signature is verified. Keep the signing identity
across upgrades, otherwise Android will refuse in-place updates.

This is NOT a distribution/redistribution licence or a network-isolation tool.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import struct
import subprocess
import tempfile
import zipfile
from villagelife.core.limits import validate_apk_archive, MAX_ARCHIVE_ENTRIES

# Recoverable endpoint configuration from the verified historical client.
PATCHES={
 b'https://playvlg.playdemic.com/web/':b'http://10.0.2.2/web/',
 b'https://playvlg.playdemic.com/':b'http://10.0.2.2/',
 b'http://vlt-prod.cdn.playdemic.com/assets/v270/':b'http://10.0.2.2/assets/v270/',
 b'http://vlt-prod-backup.cdn.playdemic.com/assets/v270/':b'http://10.0.2.2/assets/v270/',
}
APK_PACKAGE='com.playdemic.villagelife.android'
APK_NAME=APK_PACKAGE+'.apk'
GOOGLE_GAMES_ENABLED=b'PARAM_AND_GAMEPLAYSERVICES_GOOGLE\x00\x00\x00YES\x00'
GOOGLE_GAMES_DISABLED=b'PARAM_AND_GAMEPLAYSERVICES_GOOGLE\x00\x00\x00NO\x00\x00'

# The authored gem screen is a real-money Google Play store front.  Pressing
# the "+" button used to fault the render thread at 0xfffffff0 because the
# client keeps sale-window epochs in signed 32-bit integers: an EndEpoch at or
# above 2**31 becomes negative, Script_1925 filters it out with signed
# branches, and the gem purchase index stays at -1.  The revival server now
# returns a valid signed sale window, so the authored screen and its HUD sale
# banner load normally.  The stubs below remain available as an opt-in
# diagnostic for a client pointed at a server with no sale data; they are not
# applied by default because they leave the banner art unassigned.
# Verified against the 241.0.5.270.0 ARM32 library; a different build fails
# the expected-instruction check rather than being silently corrupted.
GEM_SCREEN_OPENER=0x3ce2bc              # Script_2158_StateSequenceOpenGemScreen
GEM_SCREEN_OPENER_ORIGINAL=0xE59F3070   # ldr r3, [pc, #0x70]
GEM_SCREEN_OPENER_PATCHED=0xE12FFF1E    # bx lr

# The gem-sale promo element under the gem counter is refreshed from
# Script_3707_GemPurchaseSoftControlUpdate.  Its index comes from
# Script_1925_IAPModelGetGemPurchaseSoftControlIndex.  With no matching sale
# data the index is -1 and Script_3707 scales it by 16, reading at 0xfffffff0.
# The server-side signed EndEpoch fix keeps the index valid; this stub is only
# for diagnostics and is not applied by default.
GEM_SALE_UPDATE=0x46e0e0                # Script_3707_GemPurchaseSoftControlUpdate
GEM_SALE_UPDATE_ORIGINAL=0xE92D41F0     # push {r4, r5, r6, r7, r8, lr}
GEM_SALE_UPDATE_PATCHED=0xE12FFF1E      # bx lr

# Gem-store offers are real-money Google Play products.  The delisted package
# has no product records, so tapping an offer only raises Play's "item not
# available" and "Purchase Incomplete" dialogs and grants nothing.  Send the
# tap to the local server instead: Script_2290_ServerBuyStoreItem already
# speaks ClientMaterialService/BuyStoreItem, which the revival server owns.
# The currency_payment id is marked with GEM_PACK_OFFSET so the server can
# tell a gem pack from an ordinary store-item id without any billing receipt.
# Verified against the 241.0.5.270.0 ARM32 library.
GEM_PURCHASE_CALL=0x3199e0              # mov r0, r5 (currency_payment id)
GEM_PURCHASE_CALL_ORIGINAL=0xE1A00005
GEM_PURCHASE_CALL_PATCHED=0xE2850801    # add r0, r5, #0x10000
GEM_PURCHASE_BRANCH=0x3199e4            # bl Script_2031_PaymentsModelMakePayment
GEM_PURCHASE_BRANCH_ORIGINAL=0xEB02B18F
GEM_PURCHASE_BRANCH_PATCHED=0xEB030A1F  # bl Script_2290_ServerBuyStoreItem
# The local server fulfils the pack inside the tap handler.  The client's
# original next-state request pointed at 410, the "Payment Status" progress
# dialog; that dialog only closes when a Google Play billing callback arrives,
# and we never create a Play payment, so it sat on screen until the user
# pressed Back.  Close the gem dialog instead: state 0 ends the current dialog
# and returns to the village, exactly like Back does.  Do NOT point this at
# 319: Script_0319's update path re-sends the selected offer every frame while
# no Play payment is pending, which loops purchases and sounds.
GEM_PURCHASE_STATE=0x319a78             # movw r1, #410
GEM_PURCHASE_STATE_ORIGINAL=0xE300119A
GEM_PURCHASE_STATE_PATCHED=0xE3001000  # movw r1, #0 (close the dialog)

# Script_0319_StateDialogGemPurchase first asks Google Play whether payments
# are possible.  A device without a signed-in Play account gets a zero result,
# which branches to the "Store is not available" alert (and repeated taps pile
# up those alerts until the client dies).  The local server fulfils every gem
# pack itself, so that verdict is irrelevant here.  Keep the call (and any
# billing side effects) but drop the branch to the alert so the authored gem
# dialog opens without requiring a Play account.
GEM_STORE_AVAILABILITY_BRANCH=0x3198c0
GEM_STORE_AVAILABILITY_BRANCH_ORIGINAL=0x0A000233  # beq 0x31a194
GEM_STORE_AVAILABILITY_BRANCH_PATCHED=0xE1A00000   # nop

# Script_3126_IAP_InitPanels (0x43f79c) calls CanMakePayments and branches to
# the "Store is not available" alert at 0x43f994 when it returns zero.  This
# runs during IAP panel initialisation and was firing repeatedly on a device
# with no Play account.  Neutralise the failure branch; the panel code still
# runs but no longer depends on a signed-in Play account.
IAP_INIT_CANMAKE_BRANCH=0x43f7a4
IAP_INIT_CANMAKE_BRANCH_ORIGINAL=0x0A000071      # beq 0x43f970
IAP_INIT_CANMAKE_BRANCH_PATCHED=0xE1A00000       # nop

# Script_2032_PaymentsModelIsBlocked (0x3c6108) calls CanMakePayments.  On
# the first zero result it returns "blocked" (1) silently, but on subsequent
# calls (r6 != 0) it branches to the same alert at 0x3c61ac.  Neutralise that
# branch so the repeated-alert loop cannot happen.
PAYMENTS_MODEL_CANMAKE_BRANCH=0x3c6118
PAYMENTS_MODEL_CANMAKE_BRANCH_ORIGINAL=0x1A00001B  # bne 0x3c618c
PAYMENTS_MODEL_CANMAKE_BRANCH_PATCHED=0xE1A00000    # nop

# Script_0319_StateDialogGemPurchase builds the offer panels only when
# Script_2032_PaymentsModelIsBlocked returns zero.  Without a signed-in Play
# account it returns one, so state 1 skips the entire panel-building block and
# state 2 finds no offers, requests state 320, and Script_0320 immediately
# reopens state 319: the dialog opens and closes forever and the store never
# appears.  The local server fulfils the offers, so force the authored build
# path here: zero the blocked flag and make the branch unconditional.  This
# leaves Script_2032 itself untouched for any other caller.
GEM_STORE_BLOCKED_FLAG=0x3197b4          # subs r6, r0, #0
GEM_STORE_BLOCKED_FLAG_ORIGINAL=0xE2506000
GEM_STORE_BLOCKED_FLAG_PATCHED=0xE3A06000  # mov r6, #0
GEM_STORE_BLOCKED_BRANCH=0x3197b8        # beq 0x31a3d4
GEM_STORE_BLOCKED_BRANCH_ORIGINAL=0x0A000305
GEM_STORE_BLOCKED_BRANCH_PATCHED=0xEA000305  # b 0x31a3d4

# Script_2246_ServerProcessMessages only accepts the type-1 inventory-refresh
# message once every 60 seconds.  A local gem pack must update the wallet on
# every tap, so the throttle branch is disabled (the server still sends one
# notice per purchase).
INVENTORY_REFRESH_THROTTLE=0x3df75c
INVENTORY_REFRESH_THROTTLE_ORIGINAL=0xDAFFFFBE  # ble (skip within 60s)
INVENTORY_REFRESH_THROTTLE_PATCHED=0xE1A00000   # nop

# Gem purchase feedback: hook the gem amount calculation (Script_1924) so the
# client shows gem bubbles and plays purchase sounds through the existing HUD
# spew/audio system.  The cave at 0x60d9a8 is a zero gap between .rodata and
# .data.rel.ro.local.  Extending PT_LOAD[2] p_filesz/p_memsz to 0x60e000 maps
# the cave as executable.  Verified against the 241.0.5.270.0 ARM32 library.
GEM_FEEDBACK_CAVE_VADDR=0x60d9a8
GEM_FEEDBACK_CAVE_FILESZ=0x60e000
GEM_FEEDBACK_PATCH_GEMAMOUNT=0x3199fc      # bl Script_1924_IAPModelGetGemsAmount
GEM_FEEDBACK_PATCH_ORIGINAL=0xEB029F2B    # bl 0x3c16b0
# BL to cave: target=0x60d9a8, PC=0x319a04, imm=(0x60d9a8-0x319a04)/4=0xBCFE9
GEM_FEEDBACK_PATCH_PATCHED=0xEB0BCFE9     # bl 0x60d9a8
# "CurrencyBuy" is not present in the shipped .so, so it is embedded in the
# trampoline blob below at this cave-relative address.
GEM_FEEDBACK_CURRENCY_STR_VADDR=0x60da68

# Trampoline bytes (204 bytes) for the cave at GEM_FEEDBACK_CAVE_VADDR.
# Produced with keystone-engine, verified with capstone:
#   push {r4,r5,r6,r7,r8,lr}; mov r0,r5; bl Script_1924
#   mov r4,r0; cmp r4,#0; ble done
#   GetWorldTransform(r0=outBuffer, r1=0x33e8) x2
#   SpewAddHud(r4, 0x143, pos1, pos2)
#   GetSFXCode("RewardBubblesCreated"); GI_StartFX
#   GetSFXCode("CurrencyBuy"); GI_StartFX
#   done: mov r0,r4; pop {r4,r5,r6,r7,r8,pc}
# The library is position-independent (and libhoudini relocates it), so string
# addresses are loaded PC-relative (ldr literal offset + add r0,pc,r0), never
# as absolute movw/movt constants.  BL calls are already PC-relative.
# Preserves r4-r11 and r5 (the caller reuses r5 after the call), avoids the
# callee-saved d8, and leaves sp 8-byte aligned at every call.
GEM_FEEDBACK_TRAMPOLINE=bytes([
    0xF0,0x41,0x2D,0xE9,0x05,0x00,0xA0,0xE1,0x3E,0xCF,0xF6,0xEB,
    0x00,0x40,0xA0,0xE1,0x00,0x00,0x54,0xE3,0x1F,0x00,0x00,0xDA,
    0x60,0xD0,0x4D,0xE2,0x38,0x00,0x8D,0xE2,0xE8,0x13,0x03,0xE3,
    0xD9,0x6F,0xF6,0xEB,0x10,0x00,0x8D,0xE2,0xE8,0x13,0x03,0xE3,
    0xD6,0x6F,0xF6,0xEB,0x50,0x20,0x9D,0xE5,0x15,0x7A,0xDD,0xED,
    0x04,0x7A,0xB1,0xEE,0x87,0x7A,0x77,0xEE,0x90,0x3A,0x17,0xEE,
    0x58,0x00,0x9D,0xE5,0x00,0x00,0x8D,0xE5,0x28,0x00,0x9D,0xE5,
    0x04,0x00,0x8D,0xE5,0x2C,0x00,0x9D,0xE5,0x08,0x00,0x8D,0xE5,
    0x30,0x00,0x9D,0xE5,0x0C,0x00,0x8D,0xE5,0x04,0x00,0xA0,0xE1,
    0x43,0x11,0x00,0xE3,0x74,0xBD,0xF9,0xEB,0x34,0x00,0x9F,0xE5,
    0x00,0x00,0x8F,0xE0,0x25,0x3C,0xF6,0xEB,0x41,0x00,0xF1,0xEB,
    0x28,0x00,0x9F,0xE5,0x00,0x00,0x8F,0xE0,0x21,0x3C,0xF6,0xEB,
    0x3D,0x00,0xF1,0xEB,0x60,0xD0,0x8D,0xE2,0x04,0x00,0xA0,0xE1,
    0xF0,0x81,0xBD,0xE8,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0xF4,0xEA,0xF9,0xFF,
    0x30,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x43,0x75,0x72,0x72,0x65,0x6E,0x63,0x79,0x42,0x75,0x79,0x00,
])


# GI_APPSTORE_GetPriceForID (0x226b3c) is a thin wrapper that tail-calls the
# Java helper PDNativeMethods.JAVA_GetPriceForID.  With no Play product record
# for the delisted package that helper answers with the literal text "error",
# which is what the offer cards showed as their price.  Gem packs are fulfilled
# by the local server for no real money, so return a static authored "Free"
# label instead of the Java answer.
#
# The replacement keeps the original call contract (r0 = price text, r1 is
# ignored) and is position independent: load the string's cave-relative delta,
# add the pc, return.  No ELF relocation covers the literal slot, so a plain
# delta stays correct after libhoudini relocates the library.  The string sits
# in the same zero gap as the purchase-feedback trampoline, so the cave must
# already be mapped by add_gem_purchase_feedback (this patch runs after it).
GEM_FREE_PRICE_FUNCTION=0x226b3c
GEM_FREE_PRICE_WORDS=(0xE59F0018,0xE1A03001,0xE59F2014,0xE3A0102A,
                      0xE79F0000,0xE79F2002,0xE5900000,0xEA02846B)
GEM_FREE_PRICE_PATCH_WORDS=(0xE59F001C,   # ldr r0,[pc,#0x1c] -> literal
                            0xE08F0000,   # add r0,pc,r0
                            0xE12FFF1E)   # bx lr
GEM_FREE_PRICE_LITERAL=0x226b60        # existing pool word used above
GEM_FREE_PRICE_LITERAL_ORIGINAL=0x3F90A8
GEM_FREE_PRICE_STR_VADDR=0x60dba8      # "Free\0", past the feedback trampoline
GEM_FREE_PRICE_TEXT=b'Free\x00'
# add r0,pc,r0 runs at 0x226b40, so its pc is 0x226b48.
GEM_FREE_PRICE_PC_BASE=GEM_FREE_PRICE_FUNCTION+0xC

# The authored sale card's ButtonCopy is
#   [z0.7][s&ffff0000x0.075]@REGULAR_PRICE@[/s][z1.0]\n@SALE_PRICE@
# (the newline is a real 0x0a byte in the decompressed game table).  Both
# @REGULAR_PRICE@ and @SALE_PRICE@ resolve to the same local "Free" label, so
# the two-token replace leaves a struck-through "Free" above a second "Free".
# Repoint the first token literal at the whole template: the first replace then
# consumes the decorated string and substitutes the single price, and the
# second token no longer matches.  The template lives in the same mapped code
# cave as the price/feedback stubs.
GEM_CARD_TEMPLATE_TOKEN_LITERAL=0x31a3a4
GEM_CARD_TEMPLATE_TOKEN_ORIGINAL=0x29220C
GEM_CARD_TEMPLATE_TOKEN_PC_BASE=0x31AC0C   # add r2,pc,r2 at 0x31ac04
GEM_CARD_TEMPLATE_VADDR=0x60DC00
# The source string still carries the XML entity "&amp;" at replace time; the
# client only decodes it when it renders the markup, so the template must be
# matched in its raw form.
GEM_CARD_TEMPLATE=(b'[z0.7][s&amp;ffff0000x0.075]@REGULAR_PRICE@[/s]'
                   b'[z1.0]\n@SALE_PRICE@\x00')

# The sale badge is a separate lookup keyed by SaleTag/SaleTagCopy.  Rename
# both literals in place to same-length variants so the card lookup misses;
# the authored non-sale set already omits these keys, so a miss is safe.
GEM_SALE_BADGE_KEYS=(
    (0x5ADC3C, b'SaleTag\x00', b'SaleTaw\x00'),
    (0x5ADC44, b'SaleTagCopy\x00', b'SaleTagCopx\x00'),
)

# Tapping the authored "Get Gems"/"Free!" tile (PanelType 2) opens
# Script_0392_StateDialogOfferWall, which cannot load and leaves a black
# screen.  Redirect only that branch (keep it conditional on PanelType == 2)
# to the item loop's continue label so the tile stays visible but does nothing.
GEM_OFFER_WALL_BRANCH=0x31999C
GEM_OFFER_WALL_BRANCH_ORIGINAL=0x0A00050B  # beq 0x31add0
GEM_OFFER_WALL_BRANCH_PATCHED=0x0AFFFFED   # beq 0x319958 (continue item loop)


def digest(path:Path)->str:
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def _replace_arm_word(data:bytes,offset:int,original:int,patched:int)->bytes:
    """Swap one verified ARM instruction so a client rebuild cannot drift."""
    if len(data) < offset+4:
        raise ValueError('Unsupported client build: native library is too small')
    found=struct.unpack_from('<I',data,offset)[0]
    if found!=original:
        raise ValueError(f'Unsupported client build at {offset:#x}: '
                         f'found {found:#010x} expected {original:#010x}')
    return data[:offset]+struct.pack('<I',patched)+data[offset+4:]

def _replace_bytes(data:bytes,offset:int,original:bytes,patched:bytes)->bytes:
    """Swap one verified string literal without changing its length."""
    if len(patched)!=len(original):
        raise ValueError('Replacement must preserve the original byte length')
    if len(data) < offset+len(original):
        raise ValueError('Unsupported client build: native library is too small')
    found=bytes(data[offset:offset+len(original)])
    if found!=original:
        raise ValueError(f'Unsupported client build at {offset:#x}: '
                         f'found {found!r} expected {original!r}')
    return data[:offset]+patched+data[offset+len(original):]

def neutralize_gem_screen(data:bytes)->bytes:
    """Make the delisted gem screen unreachable instead of crashing the client."""
    return _replace_arm_word(data,GEM_SCREEN_OPENER,GEM_SCREEN_OPENER_ORIGINAL,
                             GEM_SCREEN_OPENER_PATCHED)

def neutralize_gem_sale_update(data:bytes)->bytes:
    """Stop the promo updater indexing its control list with the -1 sentinel."""
    return _replace_arm_word(data,GEM_SALE_UPDATE,GEM_SALE_UPDATE_ORIGINAL,
                             GEM_SALE_UPDATE_PATCHED)

def redirect_gem_purchase(data:bytes)->bytes:
    """Route gem-offer taps to the local server instead of Google Play."""
    data=_replace_arm_word(data,GEM_PURCHASE_CALL,GEM_PURCHASE_CALL_ORIGINAL,
                           GEM_PURCHASE_CALL_PATCHED)
    data=_replace_arm_word(data,GEM_PURCHASE_BRANCH,GEM_PURCHASE_BRANCH_ORIGINAL,
                           GEM_PURCHASE_BRANCH_PATCHED)
    return _replace_arm_word(data,GEM_PURCHASE_STATE,GEM_PURCHASE_STATE_ORIGINAL,
                             GEM_PURCHASE_STATE_PATCHED)

def allow_iap_init_without_play_account(data:bytes)->bytes:
    """Stop IAP panel init from showing the store-unavailable alert.

    Script_3126_IAP_InitPanels calls GI_APPSTORE_CanMakePayments and branches
    to the alert when it returns zero.  Neutralise only that branch; the call
    and any billing initialisation it does are preserved.
    """
    return _replace_arm_word(data,IAP_INIT_CANMAKE_BRANCH,
                             IAP_INIT_CANMAKE_BRANCH_ORIGINAL,
                             IAP_INIT_CANMAKE_BRANCH_PATCHED)

def allow_payments_model_without_play_account(data:bytes)->bytes:
    """Stop PaymentsModelIsBlocked from looping the store-unavailable alert.

    Script_2032_PaymentsModelIsBlocked calls CanMakePayments; if it returns
    zero and r6 is already non-zero, it branches to the alert at 0x3c618c.
    Neutralise that branch so the function returns "blocked" silently instead
    of piling up alerts.
    """
    return _replace_arm_word(data,PAYMENTS_MODEL_CANMAKE_BRANCH,
                             PAYMENTS_MODEL_CANMAKE_BRANCH_ORIGINAL,
                             PAYMENTS_MODEL_CANMAKE_BRANCH_PATCHED)

def allow_gem_store_without_play_account(data:bytes)->bytes:
    """Open the authored gem dialog even when Play reports no payment ability.

    Script_0319_StateDialogGemPurchase calls GI_APPSTORE_CanMakePayments and
    branches to the "Store is not available" alert when it returns zero.  Gem
    packs are fulfilled by the local server, so the dialog must not depend on
    a signed-in Play account.  The call itself is preserved (it may initialise
    billing state); only its failure branch is neutralised.
    """
    return _replace_arm_word(data,GEM_STORE_AVAILABILITY_BRANCH,
                             GEM_STORE_AVAILABILITY_BRANCH_ORIGINAL,
                             GEM_STORE_AVAILABILITY_BRANCH_PATCHED)

def open_gem_store_without_play_account(data:bytes)->bytes:
    """Build the gem-offer panels even when Play reports payments are blocked.

    Script_0319_StateDialogGemPurchase gates its entire panel-building block on
    Script_2032_PaymentsModelIsBlocked returning zero.  With no Play account it
    returns one, so the panels are never built and the dialog open/close loop
    never settles.  Zero the flag and make the branch unconditional so the
    authored store is constructed; Script_2032 itself is left untouched.
    """
    data=_replace_arm_word(data,GEM_STORE_BLOCKED_FLAG,
                           GEM_STORE_BLOCKED_FLAG_ORIGINAL,
                           GEM_STORE_BLOCKED_FLAG_PATCHED)
    return _replace_arm_word(data,GEM_STORE_BLOCKED_BRANCH,
                             GEM_STORE_BLOCKED_BRANCH_ORIGINAL,
                             GEM_STORE_BLOCKED_BRANCH_PATCHED)

def enable_inventory_refresh_every_purchase(data:bytes)->bytes:
    """Remove the client's 60-second throttle on inventory-refresh messages."""
    return _replace_arm_word(data,INVENTORY_REFRESH_THROTTLE,
                             INVENTORY_REFRESH_THROTTLE_ORIGINAL,
                             INVENTORY_REFRESH_THROTTLE_PATCHED)

def add_gem_purchase_feedback(data:bytes)->bytes:
    """Add gem bubbles and purchase sounds when a local gem pack is bought.

    Extends PT_LOAD[2] to map the zero gap at 0x60d9a8..0x60e000 as executable,
    writes a trampoline there that hooks Script_1924_IAPModelGetGemsAmount,
    and patches the call site at 0x3199fc to enter the trampoline instead.
    """
    # Verify ELF header
    if len(data) < 0x34:
        raise ValueError('Unsupported client build: ELF header too small')
    # Check ELF magic
    if data[:4] != b'\x7fELF':
        raise ValueError('Unsupported client build: not an ELF file')
    # e_phoff at 0x1c, e_phentsize at 0x2a, e_phnum at 0x2c
    e_phoff = struct.unpack_from('<I', data, 0x1c)[0]
    e_phentsize = struct.unpack_from('<H', data, 0x2a)[0]
    e_phnum = struct.unpack_from('<H', data, 0x2c)[0]
    if e_phnum < 3 or e_phentsize != 32:
        raise ValueError('Unsupported client build: unexpected program header layout')
    # PT_LOAD[2] entry
    ph2_off = e_phoff + 2 * e_phentsize
    p_type, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_flags, p_align = struct.unpack_from('<IIIIIIII', data, ph2_off)
    if p_type != 1 or p_offset != 0 or p_vaddr != 0 or p_filesz != 0x60d9a8 or p_memsz != 0x60d9a8:
        raise ValueError(f'Unsupported client build: PT_LOAD[2] mismatch at {ph2_off:#x}')
    # Verify the cave region is all zeros
    cave_off = GEM_FEEDBACK_CAVE_VADDR
    cave_len = GEM_FEEDBACK_CAVE_FILESZ - GEM_FEEDBACK_CAVE_VADDR  # 0x658
    if len(data) < cave_off + cave_len:
        raise ValueError('Unsupported client build: library too small for cave')
    if any(b != 0 for b in data[cave_off:cave_off+cave_len]):
        raise ValueError('Unsupported client build: cave region not zero')
    if len(GEM_FEEDBACK_TRAMPOLINE) > cave_len:
        raise ValueError('Trampoline too large for cave')
    # Verify the branch site instruction matches
    branch_off = GEM_FEEDBACK_PATCH_GEMAMOUNT
    if len(data) < branch_off + 4:
        raise ValueError('Unsupported client build: branch site out of range')
    found = struct.unpack_from('<I', data, branch_off)[0]
    if found != GEM_FEEDBACK_PATCH_ORIGINAL:
        raise ValueError(f'Unsupported client build at {branch_off:#x}: '
                         f'found {found:#010x} expected {GEM_FEEDBACK_PATCH_ORIGINAL:#010x}')
    # Apply changes
    data = bytearray(data)
    # 1. Extend PT_LOAD[2] p_filesz and p_memsz to GEM_FEEDBACK_CAVE_FILESZ
    struct.pack_into('<I', data, ph2_off + 0x10, GEM_FEEDBACK_CAVE_FILESZ)  # p_filesz
    struct.pack_into('<I', data, ph2_off + 0x14, GEM_FEEDBACK_CAVE_FILESZ)  # p_memsz
    # 2. Write trampoline at cave
    data[cave_off:cave_off+len(GEM_FEEDBACK_TRAMPOLINE)] = GEM_FEEDBACK_TRAMPOLINE
    # 3. Patch branch at 0x3199fc to jump to cave
    struct.pack_into('<I', data, branch_off, GEM_FEEDBACK_PATCH_PATCHED)
    return bytes(data)

def show_free_gem_prices(data:bytes)->bytes:
    """Make GI_APPSTORE_GetPriceForID return the authored "Free" label.

    The Java helper behind this wrapper reports "error" when the delisted
    package has no Play product record.  Replace the wrapper with a tiny
    position-independent stub that returns a static string living in the
    already-mapped code cave, so offer cards read "Free" instead of "error".
    """
    if len(data) < GEM_FREE_PRICE_STR_VADDR+len(GEM_FREE_PRICE_TEXT):
        raise ValueError('Unsupported client build: library too small for price label')
    # The cave must be mapped (and readable) before we point at it.
    e_phoff = struct.unpack_from('<I', data, 0x1c)[0]
    e_phentsize = struct.unpack_from('<H', data, 0x2a)[0]
    e_phnum = struct.unpack_from('<H', data, 0x2c)[0]
    if e_phnum < 3 or e_phentsize != 32:
        raise ValueError('Unsupported client build: unexpected program header layout')
    ph2_off = e_phoff + 2 * e_phentsize
    seg = struct.unpack_from('<IIIIIIII', data, ph2_off)
    if seg[1] != 0 or seg[2] != 0 or seg[4] < GEM_FREE_PRICE_STR_VADDR+len(GEM_FREE_PRICE_TEXT):
        raise ValueError('Unsupported client build: code cave is not mapped; '
                         'apply add_gem_purchase_feedback first')
    for index,word in enumerate(GEM_FREE_PRICE_WORDS):
        found=struct.unpack_from('<I',data,GEM_FREE_PRICE_FUNCTION+index*4)[0]
        if found!=word:
            raise ValueError(f'Unsupported client build at {GEM_FREE_PRICE_FUNCTION+index*4:#x}: '
                             f'found {found:#010x} expected {word:#010x}')
    literal=struct.unpack_from('<I',data,GEM_FREE_PRICE_LITERAL)[0]
    if literal!=GEM_FREE_PRICE_LITERAL_ORIGINAL:
        raise ValueError(f'Unsupported client build at {GEM_FREE_PRICE_LITERAL:#x}: '
                         f'found {literal:#010x} expected {GEM_FREE_PRICE_LITERAL_ORIGINAL:#010x}')
    start=GEM_FREE_PRICE_STR_VADDR
    if any(b!=0 for b in data[start:start+len(GEM_FREE_PRICE_TEXT)]):
        raise ValueError('Unsupported client build: price label slot is not empty')
    data=bytearray(data)
    for index,word in enumerate(GEM_FREE_PRICE_PATCH_WORDS):
        struct.pack_into('<I',data,GEM_FREE_PRICE_FUNCTION+index*4,word)
    delta=(GEM_FREE_PRICE_STR_VADDR-GEM_FREE_PRICE_PC_BASE)&0xFFFFFFFF
    struct.pack_into('<I',data,GEM_FREE_PRICE_LITERAL,delta)
    data[start:start+len(GEM_FREE_PRICE_TEXT)]=GEM_FREE_PRICE_TEXT
    return bytes(data)

def simplify_free_gem_card(data:bytes)->bytes:
    """Drop the authored sale decoration from locally free gem cards.

    The local server serves the HUD sale set so the top-left art and header
    stay, but every card price is "Free".  The authored sale card draws a
    struck-through regular price and a badge.  Replace the whole strike
    template with the single price, rename the badge lookup keys so they miss,
    and make the PanelType 2 offer tile inert.
    """
    data=_replace_arm_word(data,GEM_OFFER_WALL_BRANCH,
                           GEM_OFFER_WALL_BRANCH_ORIGINAL,
                           GEM_OFFER_WALL_BRANCH_PATCHED)
    for offset,original,patched in GEM_SALE_BADGE_KEYS:
        data=_replace_bytes(data,offset,original,patched)
    # The cave must already be mapped by add_gem_purchase_feedback.
    e_phoff=struct.unpack_from('<I',data,0x1c)[0]
    e_phentsize=struct.unpack_from('<H',data,0x2a)[0]
    e_phnum=struct.unpack_from('<H',data,0x2c)[0]
    if e_phnum<3 or e_phentsize!=32:
        raise ValueError('Unsupported client build: unexpected program header layout')
    ph2_off=e_phoff+2*e_phentsize
    seg=struct.unpack_from('<IIIIIIII',data,ph2_off)
    end=GEM_CARD_TEMPLATE_VADDR+len(GEM_CARD_TEMPLATE)
    if seg[1]!=0 or seg[2]!=0 or seg[4]<end:
        raise ValueError('Unsupported client build: code cave is not mapped; '
                         'apply add_gem_purchase_feedback first')
    literal=struct.unpack_from('<I',data,GEM_CARD_TEMPLATE_TOKEN_LITERAL)[0]
    if literal!=GEM_CARD_TEMPLATE_TOKEN_ORIGINAL:
        raise ValueError(f'Unsupported client build at {GEM_CARD_TEMPLATE_TOKEN_LITERAL:#x}: '
                         f'found {literal:#010x} expected {GEM_CARD_TEMPLATE_TOKEN_ORIGINAL:#010x}')
    if any(b!=0 for b in data[GEM_CARD_TEMPLATE_VADDR:end]):
        raise ValueError('Unsupported client build: card template slot is not empty')
    data=bytearray(data)
    delta=(GEM_CARD_TEMPLATE_VADDR-GEM_CARD_TEMPLATE_TOKEN_PC_BASE)&0xFFFFFFFF
    struct.pack_into('<I',data,GEM_CARD_TEMPLATE_TOKEN_LITERAL,delta)
    data[GEM_CARD_TEMPLATE_VADDR:end]=GEM_CARD_TEMPLATE
    return bytes(data)

def patch_library(data:bytes, transport_key: str | None = None, *,
                  gem_screen_inert: bool = False,
                  local_gem_purchases: bool = True)->bytes:
    original=data
    for old,new in PATCHES.items():
        if transport_key is not None:
            if len(transport_key) != 12 or any(c not in 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_' for c in transport_key):
                raise ValueError('Invalid native transport capability')
            new = new.replace(b'10.0.2.2/', b'10.0.2.2/' + transport_key.encode('ascii') + b'/')
        if len(new)>len(old):raise ValueError('Replacement exceeds original binary constant')
        count=data.count(old+b'\0')
        if count!=1:raise ValueError(f'Expected exactly one original endpoint; found {count}')
        pos=data.index(old+b'\0')
        data=data[:pos]+new+b'\0'*(len(old)-len(new))+data[pos+len(old):]
    # This client build enables the optional Google Play Games integration,
    # which attempts a Google sign-in even though the private local game server
    # authenticates locally. Disable that integration in the user's prepared
    # copy; achievements/leaderboards tied to Google Play Games will be absent.
    google_count=data.count(GOOGLE_GAMES_ENABLED)
    if google_count>1:
        raise ValueError('Google Play Games setting is ambiguous in the supplied client')
    google_games_disabled=google_count==1
    if google_games_disabled:
        data=data.replace(GOOGLE_GAMES_ENABLED,GOOGLE_GAMES_DISABLED)
    if gem_screen_inert:
        data=neutralize_gem_screen(data)
        data=neutralize_gem_sale_update(data)
    if local_gem_purchases:
        data=redirect_gem_purchase(data)
        data=allow_gem_store_without_play_account(data)
        data=allow_iap_init_without_play_account(data)
        data=allow_payments_model_without_play_account(data)
        data=open_gem_store_without_play_account(data)
        data=enable_inventory_refresh_every_purchase(data)
        data=add_gem_purchase_feedback(data)
        data=show_free_gem_prices(data)
        data=simplify_free_gem_card(data)
    if data==original:raise ValueError('No original endpoint strings were changed')
    return data

def unpack_game(source:Path,out:Path)->tuple[Path,Path]:
    """Extract one APK and one OBB to a private directory, with archive bounds."""
    source=source.expanduser().resolve(strict=True)
    out=out.expanduser().resolve();out.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(source) as archive:
        if len(archive.infolist()) > MAX_ARCHIVE_ENTRIES:
            raise ValueError('XAPK contains too many entries')
        members={v.filename:v for v in archive.infolist() if not v.is_dir()}
        # APKPure XAPKs commonly put the expansion file below Android/obb/;
        # only the package-named base APK and its package-named main OBB are
        # acceptable.  Do not select an arbitrary split APK or unrelated OBB.
        apks=[v for v in members.values() if Path(v.filename).name == APK_NAME]
        obbs=[v for v in members.values()
              if Path(v.filename).name.startswith('main.')
              and Path(v.filename).name.endswith('.'+APK_PACKAGE+'.obb')]
        if len(apks)!=1 or len(obbs)!=1:
            raise ValueError('Expected one package APK and one matching main OBB in the supplied original XAPK')
        if apks[0].file_size>300*1024*1024 or obbs[0].file_size>3*1024**3:
            raise ValueError('Unexpected oversized APK or expansion file')
        raw=out/'original-client.apk';expansion=out/Path(obbs[0].filename).name
        for entry,target in ((apks[0],raw),(obbs[0],expansion)):
            temporary=target.with_suffix(target.suffix+'.incomplete')
            try:
                with archive.open(entry) as src, temporary.open('wb') as dst:
                    shutil.copyfileobj(src,dst,1024*1024)
                os.replace(temporary,target)
            finally:temporary.unlink(missing_ok=True)
    return raw,expansion

def make_unsigned(original_apk:Path,out:Path, transport_key: str | None = None, *,
                  gem_screen_inert: bool = False,
                  local_gem_purchases: bool = True)->Path:
    target=out/'client-local-unsigned.apk'
    with zipfile.ZipFile(original_apk) as source,zipfile.ZipFile(target,'w') as dest:
        validate_apk_archive(source)
        if 'lib/armeabi-v7a/libpdandroid.so' not in source.namelist():
            raise ValueError('Unsupported original APK: ARM32 game library absent')
        for entry in source.infolist():
            if entry.is_dir() or entry.filename.upper().startswith('META-INF/'):continue
            raw=source.read(entry)
            if entry.filename=='lib/armeabi-v7a/libpdandroid.so':
                raw=patch_library(raw, transport_key, gem_screen_inert=gem_screen_inert,
                                  local_gem_purchases=local_gem_purchases)
            dest.writestr(entry,raw)
    return target

def sign_local(unsigned:Path,out:Path,java_home:Path|None=None)->Path:
    """Java v1 signing matches the historical private setup; check Android compatibility before use.

    Signing secrets remain in the private app-data directory. No signing
    credentials are printed or written to the repository.
    """
    if java_home:
        base=java_home/'bin'
        keytool=str(base/'keytool.exe') if os.name=='nt' else str(base/'keytool')
        signer=str(base/'jarsigner.exe') if os.name=='nt' else str(base/'jarsigner')
    else:
        keytool=shutil.which('keytool');signer=shutil.which('jarsigner')
    if not keytool or not signer:
        raise FileNotFoundError('Java JDK keytool and jarsigner required for the private client')
    sign_dir=out/'signing';sign_dir.mkdir(parents=True,exist_ok=True)
    legacy_key=sign_dir/'village-local-signing.p12'
    legacy_password=sign_dir/'private-password.txt'
    identity = sign_dir if legacy_key.exists() or legacy_password.exists() else sign_dir/'identity'
    key=identity/'village-local-signing.p12'
    password_file=identity/'private-password.txt'
    if key.exists()!=password_file.exists():
        raise ValueError('Existing signing identity is incomplete; restore its backup before proceeding')
    if not key.exists():
        password=secrets.token_urlsafe(32)
        env={**os.environ,'VL_SIGNING_PASSWORD':password}
        with tempfile.TemporaryDirectory(prefix='.identity-',dir=sign_dir) as pending:
            pending=Path(pending)
            cmd=[keytool,'-genkeypair','-alias','preservation-local',
                 '-keystore',str(pending/key.name),'-storetype','PKCS12',
                 '-storepass:env','VL_SIGNING_PASSWORD',
                 '-keyalg','RSA','-keysize','2048','-validity','3650',
                 '-dname','CN=Village Life Private Local Test']
            subprocess.run(cmd,check=True,timeout=90,env=env,capture_output=True,text=True,
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            (pending/password_file.name).write_text(password,encoding='utf-8')
            try:os.chmod(pending/password_file.name,0o600)
            except OSError:pass
            # Publish the pair together; cancelled first setup cannot leave one half.
            pending.rename(identity)
    else:
        password=password_file.read_text(encoding='utf-8')
    env={**os.environ,'VL_SIGNING_PASSWORD':password}
    signed=out/'client-local-signed.apk'
    subprocess.run([signer,'-keystore',str(key),'-storepass:env','VL_SIGNING_PASSWORD',
                    '-digestalg','SHA-256','-sigalg','SHA256withRSA',
                    '-signedjar',str(signed),str(unsigned),'preservation-local'],
                    check=True,timeout=180,env=env,capture_output=True,text=True,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    # -strict returns exit code 4 for the expected locally self-signed
    # preservation certificate on current JDKs.  Verification without strict
    # still fails for a broken/tampered archive, while accepting that this is
    # deliberately not a publicly trusted Android signing certificate.
    checked=subprocess.run([signer,'-verify',str(signed)],
                           check=False,timeout=60,env=env,capture_output=True,text=True,
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if checked.returncode:
        detail=(checked.stderr or checked.stdout).strip().replace('\r',' ').replace('\n',' ')[:240]
        raise ValueError('Local APK signature verification failed'+(': '+detail if detail else ''))
    return signed

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--xapk',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True,
                        help='Private runtime directory outside Git/release output')
    parser.add_argument('--java-home',type=Path)
    parser.add_argument('--prepare-data',action='store_true',help='Derive local runtime tables and resource offsets')
    parser.add_argument('--skip-sign',action='store_true',
                        help='Diagnostics only: unsigned APK cannot be installed')
    args=parser.parse_args(argv)
    args.output.mkdir(parents=True,exist_ok=True)
    receipt=args.output/'prepared-client.json'
    receipt.unlink(missing_ok=True)
    original_hash=digest(args.xapk)
    raw,obb=unpack_game(args.xapk,args.output)
    capability_file = args.output / 'transport-key.txt'
    existing_key=capability_file.read_text(encoding='ascii',errors='replace').strip() if capability_file.exists() else ''
    if len(existing_key)!=12 or any(c not in 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_' for c in existing_key):
        pending_key=capability_file.with_suffix('.txt.pending')
        pending_key.write_text(secrets.token_urlsafe(9),encoding='ascii')
        os.replace(pending_key,capability_file)
        try: os.chmod(capability_file, 0o600)
        except OSError: pass
    transport_key = capability_file.read_text(encoding='ascii').strip()
    unsigned=make_unsigned(raw,args.output,transport_key)
    if args.prepare_data:
        from villagelife.protocol.original_client.source_assets import derive_runtime_assets
        derive_runtime_assets(obb,args.output)
    with zipfile.ZipFile(unsigned) as prepared_apk:
        google_games_disabled=GOOGLE_GAMES_DISABLED in prepared_apk.read('lib/armeabi-v7a/libpdandroid.so')
    signed=None if args.skip_sign else sign_local(unsigned,args.output,args.java_home)
    if digest(args.xapk)!=original_hash:raise ValueError('Original XAPK changed during preparation')
    if signed is not None:
        pending_receipt=receipt.with_suffix('.json.pending')
        pending_receipt.write_text(json.dumps({'version':1,'archive_sha256':original_hash,
            'apk_sha256':digest(signed),'transport_key_sha256':hashlib.sha256(transport_key.encode()).hexdigest()}),encoding='utf-8')
        os.replace(pending_receipt,receipt)
    print('Original archive untouched:',True)
    print('Original archive SHA-256:',original_hash)
    print('OBB prepared:',obb)
    print('Locally patched and signed APK:',signed or 'NOT SIGNED: diagnostics only')
    print('Optional Google Play Games connection disabled in prepared copy:',google_games_disabled)
    print('Client network isolation: NOT VERIFIED. Do not bypass the launcher checks.')
    return 0

if __name__=='__main__':raise SystemExit(main())
