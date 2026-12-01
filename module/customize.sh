ui_print "- Installing ZUI Stylus Button Hijack v1.2.0"
ui_print "- Remapping Vendor_beef_Product_dead.kl (331/332 -> BUTTON_7)"
ui_print "- Remapping Vendor_17ef_Product_612b.kl (0x0c0600 -> PAGE_UP, 0x0c0601 -> PAGE_DOWN)"
set_perm_recursive "$MODPATH/system/usr/keylayout" 0 0 0755 0644
