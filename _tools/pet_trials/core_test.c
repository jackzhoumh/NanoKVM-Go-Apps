// Offline validation only. The empty visual callbacks and a synthetic
// species keep platform drivers and artwork outside this state test.
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#include "epet.h"
#include "epet_module.h"
#include "epet_save.h"
#include "epet_store.h"
static const epet_species_t sample = {.name = "SAMPLE", .temper = {1, 1, 1, 1}};
uint8_t epet_species_count(void) { return 1; }
const epet_species_t *epet_species_builtin(uint8_t i) { return &sample; }
const epet_species_t *epet_species_by_name(const char *name) {
  return strcmp(name, sample.name) ? NULL : &sample;
}
const epet_module_t *epet_module_core_get(void) { return NULL; }
bool epet_modules_install(const epet_module_t *m, epet_bus_t *bus) {
  return false;
}
void epet_actor_init(epet_actor_t *a, const epet_species_t *s) {}
void epet_actor_tick(epet_actor_t *a, uint32_t t) {}
void epet_actor_play(epet_actor_t *a, const char *p, const char *r) {}
void epet_actor_ensure(epet_actor_t *a, const char *p) {}
void epet_actor_set_age(epet_actor_t *a, uint8_t n) {}
static unsigned char memory[2048];
static size_t used = 0;
static bool save(void *c, const char *k, const void *v, size_t n) {
  if (n > sizeof(memory)) return false;
  memcpy(memory, v, n);
  used = n;
  return true;
}
static bool read_saved(void *c, const char *k, void *v, size_t *n) {
  if (*n < used) return false;
  memcpy(v, memory, used);
  *n = used;
  return true;
}
static bool erase(void *c, const char *k) {
  used = 0;
  return true;
}
static void advance(epet_t *p, unsigned ms) {
  bool none[EPET_BTN_COUNT] = {0};
  epet_advance(p, ms, none, none);
}
static int compare_start(void) {
  epet_t a = {0}, b = {0};
  epet_store_t st = {read_saved, save, erase, NULL};
  epet_store_set(&st);
  epet_seed_random(12);
  epet_init(&a);
  advance(&a, 6000);
  if (!epet_apply_action(&a, EPET_ACT_FEED) || !epet_save_pet(&a)) return 2;
  FILE *f = fopen("record", "wb");
  if (f == NULL || fwrite(memory, 1, used, f) != used || fclose(f)) return 3;
  memset(memory, 0, sizeof(memory));
  f = fopen("record", "rb");
  if (f == NULL || fread(memory, 1, used, f) != used || fclose(f)) return 4;
  if (epet_load_pet(&b) != EPET_LOAD_OK || b.age_ms != a.age_ms ||
      a.hunger != b.hunger)
    return 5;
  long peak = 0;
  char line[128];
  f = fopen("/proc/self/status", "r");
  if (!f) return 6;
  while (fgets(line, sizeof(line), f))
    if (sscanf(line, "VmHWM: %ld kB", &peak) == 1) break;
  fclose(f);
  if (peak <= 0) return 7;
  printf("%zu %ld\n", used, peak);
  return 0;
}

int main(int argc, char **argv) {
  if (argc == 2 && !strcmp(argv[1], "sample")) return compare_start();
  epet_t a = {0}, b = {0}, c = {0};
  epet_store_t store = {read_saved, save, erase, NULL};
  epet_store_set(&store);
  epet_seed_random(12);
  epet_init(&a);
  epet_init(&b);
  for (int i = 0; i < 6; i++) advance(&a, 1000);
  advance(&b, 6000);
  printf("{\"age\":[%u,%u],\"hunger\":[%.7f,%.7f],", a.age_ms, b.age_ms,
         a.hunger, b.hunger);
  float h = b.hunger;
  bool fed = epet_apply_action(&a, EPET_ACT_FEED);
  int saved = epet_save_pet(&a) && epet_load_pet(&c) == EPET_LOAD_OK &&
              c.hunger == a.hunger && a.age_ms == c.age_ms;
  memory[0] ^= 1;
  printf(
      "\"feed\":%d,\"isolated\":%d,\"roundTrip\":%d,\"bytes\":%u,"
      "\"rejectCorrupt\":%d,",
      fed, b.hunger == h, saved, (unsigned)used,
      epet_load_pet(&c) == EPET_LOAD_CORRUPT);
  epet_seed_random(10);
  epet_set_active(&a);
  uint32_t u = epet_random();
  epet_seed_random(10);
  epet_set_active(&b);
  epet_random();
  epet_set_active(&a);
  int shared = epet_random() != u;
  a.age_ms = UINT32_MAX - 999;
  a.ev_minute = a.age_ms / 60000;
  advance(&a, 2000);
  printf("\"sharedRandom\":%d,\"afterWrap\":%u}\n", shared, a.age_ms);
}
