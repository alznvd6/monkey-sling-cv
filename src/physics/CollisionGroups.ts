/** Rapier packs 16 membership bits (high) and 16 filter bits (low). */
export const COLLISION_GROUP = {
  GROUND: 1 << 0,
  STRUCTURE: 1 << 1,
  PROJECTILE: 1 << 2,
  ENVIRONMENT: 1 << 3,
  MONKEY: 1 << 4,
} as const;

export type CollisionGroupName = keyof typeof COLLISION_GROUP;

const ALL = 0xffff;

export function interactionGroups(membership: number, filter: number): number {
  return ((membership & ALL) << 16) | (filter & ALL);
}

export const COLLISION_GROUPS = {
  ground: interactionGroups(
    COLLISION_GROUP.GROUND,
    COLLISION_GROUP.STRUCTURE | COLLISION_GROUP.PROJECTILE | COLLISION_GROUP.MONKEY,
  ),
  structure: interactionGroups(
    COLLISION_GROUP.STRUCTURE,
    COLLISION_GROUP.GROUND | COLLISION_GROUP.STRUCTURE | COLLISION_GROUP.PROJECTILE | COLLISION_GROUP.MONKEY,
  ),
  projectile: interactionGroups(
    COLLISION_GROUP.PROJECTILE,
    COLLISION_GROUP.GROUND | COLLISION_GROUP.STRUCTURE | COLLISION_GROUP.MONKEY,
  ),
  monkey: interactionGroups(
    COLLISION_GROUP.MONKEY,
    COLLISION_GROUP.GROUND | COLLISION_GROUP.STRUCTURE | COLLISION_GROUP.PROJECTILE | COLLISION_GROUP.MONKEY,
  ),
} as const;

export type CollisionGroupKey = keyof typeof COLLISION_GROUPS;
