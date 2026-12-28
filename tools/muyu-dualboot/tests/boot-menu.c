#define main discovery_tests
#include "Discovery.c"
#undef main

int main (void)
{
  CHAR8 text[65537] = {0};
  assert (fread (text, 1, sizeof (text), stdin) < sizeof (text));
  Candidate = text;
  MUYU_BOOT_PROTOCOL boot = { Window, L"RO" };
  UNIXNU_CONFIG config = {0};
  assert (LoadMuyu (&boot, &config));
  assert (config.Volume == Window && !config.Error[0] && config.EntryCount == 5);
  assert (config.Timeout == 3 && config.DefaultIndex == 0);
  for (UINTN index = 0; index < 2; ++index) {
    UNIXNU_ENTRY *entry = config.Entries + index;
    assert (entry->Volume == Window && entry->Type == UniXNUEntryXnu && !entry->Confirm);
    assert (entry->Path && entry->Initrd && entry->Args);
    for (CHAR16 *args = entry->Args; *args; ++args) putchar (*args);
    putchar ('\n');
    for (CHAR16 *path = entry->Path; *path; ++path) putchar (*path);
    putchar ('\n');
  }
  assert (config.Entries[2].Action == UniXNUActionReset && config.Entries[3].Action == UniXNUActionShutdown &&
          config.Entries[4].Action == UniXNUActionTools);
}
