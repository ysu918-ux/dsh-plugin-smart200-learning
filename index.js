// DSH plugin entry. The real capability is a skill directory mounted by
// cordis.patch.yml (customSkillDirs). This entry satisfies the
// 'exports apply(ctx)' convention used by DSH plugin catalogs.
export function apply(ctx) {
  ctx.logger.info('smart200-learning skill bundle loaded')
}
