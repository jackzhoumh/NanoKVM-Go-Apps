// Bridge the unmodified epet rules to one serial Pet writer. Only values
// cross the ABI. Species, rendering and storage belong to the Python app.
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "epet.h"
#include "epet_module.h"

static const epet_species_t kSpecies = {.name = "Pet", .temper = {1, 1, 1, 1}};

uint8_t epet_species_count(void) { return 1; }
const epet_species_t *epet_species_builtin(uint8_t i) { return &kSpecies; }
const epet_module_t *epet_module_core_get(void) { return NULL; }
bool epet_modules_install(const epet_module_t *m, epet_bus_t *bus) {
  return false;
}
void epet_actor_init(epet_actor_t *a, const epet_species_t *s) {}
void epet_actor_play(epet_actor_t *a, const char *pose, const char *resume) {}
void epet_actor_ensure(epet_actor_t *a, const char *pose) {}
void epet_actor_tick(epet_actor_t *a, uint32_t ms) {}
void epet_actor_set_age(epet_actor_t *a, uint8_t age) {}

enum Need { kFood = 1, kJoy = 2, kEnergy = 4, kHygiene = 8, kHealth = 16 };
enum Field {
  kHunger,
  kHappiness,
  kRest,
  kClean,
  kLife,
  kPiles,
  kSleeping,
  kAlive,
  kSick,
  kCount
};

static void restore(epet_t *p, const float *v) {
  p->hunger = v[kHunger];
  p->happiness = v[kHappiness];
  p->energy = v[kRest];
  p->hygiene = v[kClean];
  p->health = v[kLife];
  p->poop = (uint8_t)v[kPiles];
  p->asleep = (bool)v[kSleeping];
  p->alive = (bool)v[kAlive];
  p->ev_sick = (bool)v[kSick];
}

static void snapshot(const epet_t *p, float *v) {
  v[kHunger] = p->hunger;
  v[kHappiness] = p->happiness;
  v[kRest] = p->energy;
  v[kClean] = p->hygiene;
  v[kLife] = p->health;
  v[kPiles] = p->poop;
  v[kSleeping] = p->asleep;
  v[kAlive] = p->alive;
  v[kSick] = p->ev_sick;
}

// One wall second corresponds to one simulated millisecond. Fixed steps
// keep rounding and crossings identical for segmented and single advances.
// The caller retains unbounded age and the sub-minute need clock separately.
__attribute__((visibility("default"))) int pet_step(
    float *v, unsigned count, uint32_t seed, unsigned phase, unsigned elapsed,
    unsigned action, unsigned flags, int protect) {
  if (!v || count != kCount || phase >= 60000 || elapsed > 86400 ||
      action > EPET_ACT_COUNT || flags > 31)
    return 0;
  epet_t p = {0};
  const bool buttons[EPET_BTN_COUNT] = {0};
  epet_seed_random(seed);
  epet_init(&p);
  if (action != EPET_ACT_COUNT) restore(&p, v);
  p.age_ms = phase;
  for (unsigned i = 0; i < elapsed && p.alive; ++i) {
    if (!(flags & kFood)) p.hunger = 0;
    if (!(flags & kJoy)) p.happiness = 100;
    if (!(flags & kHygiene)) {
      p.hygiene = 100;
      p.poop = 0;
    }
    if (!(flags & kEnergy)) p.energy = 80;
    epet_advance(&p, 1, buttons, buttons);
    if (!(flags & kEnergy)) {
      p.energy = v[kRest];
      p.asleep = (bool)v[kSleeping];
    }
    if (!(flags & kHealth)) {
      p.health = v[kLife];
      p.alive = true;
      p.ev_sick = (bool)v[kSick];
    } else if (protect && !p.alive) {
      p.health = 1;
      p.alive = true;
      p.ev_sick = true;
    }
  }
  if (action > 0 && action < EPET_ACT_COUNT &&
      !epet_apply_action(&p, (epet_action_t)action))
    return 0;
  if (action != EPET_ACT_COUNT && action != EPET_ACT_REVIVE) {
    if (!(flags & kFood)) p.hunger = v[kHunger];
    if (!(flags & kJoy)) p.happiness = v[kHappiness];
    if (!(flags & kHygiene)) {
      p.hygiene = v[kClean];
      p.poop = (uint8_t)v[kPiles];
    }
    if (!(flags & kEnergy)) p.energy = v[kRest];
  }
  snapshot(&p, v);
  return 1;
}
