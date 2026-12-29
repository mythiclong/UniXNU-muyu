/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Host test: cc -std=c11 -Ipackage package/ShengBattmgr.c package/tests/battmgr_estimates.c -o estimates */
#include "ShengBattmgr.h"
#include <stdio.h>

static void reading(ShengBattmgr *b, unsigned field, int value)
{
    b->value[field] = value;
    b->valid |= UINT64_C(1) << field;
}

static int check(const ShengBattmgr *b, const char *name, int full, int empty)
{
    ShengBatterySnapshot s;
    sheng_battmgr_snapshot(b, &s);
    if (s.time_to_full_min == full && s.time_to_empty_min == empty) return 0;
    fprintf(stderr, "%s: got full=%d empty=%d, expected full=%d empty=%d\n",
            name, s.time_to_full_min, s.time_to_empty_min, full, empty);
    return 1;
}

int main(void)
{
    ShengBattmgr b = {0};
    reading(&b, BmPresent, 1);
    reading(&b, BmStatus, 1);
    reading(&b, BmUsbOnline, 1);
    reading(&b, BmCurrent, -1000000); /* 1 A into the pack */
    reading(&b, BmCapacity, 7500);
    reading(&b, BmFull, 8000);
    int failures = check(&b, "no counter", -1, -1);

    reading(&b, BmCharge, 6000);
    failures += check(&b, "estimated", 120, -1);
    b.valid &= ~(UINT64_C(1) << BmCharge);
    failures += check(&b, "stale counter", -1, -1);
    reading(&b, BmTimeToFull, 3600);
    failures += check(&b, "gauge without counter", 60, -1);
    reading(&b, BmCharge, 6000);
    failures += check(&b, "gauge before estimate", 60, -1);
    reading(&b, BmTimeToFull, -1);
    failures += check(&b, "gauge unavailable", 120, -1);

    reading(&b, BmCapacity, 0);
    reading(&b, BmCharge, 0);
    failures += check(&b, "measured zero", 480, -1);
    reading(&b, BmStatus, 2);
    reading(&b, BmUsbOnline, 0);
    reading(&b, BmCurrent, 1000000);
    reading(&b, BmCapacity, 7500);
    reading(&b, BmCharge, 6000);
    failures += check(&b, "discharging", -1, 360);
    return failures != 0;
}
