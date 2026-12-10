/**
 * M5.5 Module A/G 前端测试（§五 第 14 项「前后端学习闭环 E2E」的前端一半）。
 *
 * 测的是**纯逻辑 + 契约**，不渲染 React 树：
 * 1. 五态映射（`learningVisual`）—— §三 G「视觉状态必须与真实学习状态对应」
 * 2. 导航状态机（`navigationReducer`）—— §三 A「镜头有明确状态、可中断、支持历史」
 * 3. 幂等键生成 —— §三 H「重复提交不重复增加次数」
 *
 * 断言全部对齐 `navigationState.ts` 的真实签名（`INITIAL_NAVIGATION` /
 * `camera.commandSeq` / `set-route({route,startAt})`），不按想象写。
 */
import { describe, expect, it } from 'vitest';
import {
  INITIAL_NAVIGATION,
  locationTrail,
  navigationReducer,
  type NavigationState,
} from '@/navigation/navigationState';
import { learningVisual, LEARNING_VISUAL_LABEL, isDue, WEAK_THRESHOLD } from '@/types/learning';
import type { ProgressDTO } from '@/types/learning';
import { newAttemptId } from '@/api/learning';

/** 造一个最小 ProgressDTO：只填被测字段，其余给稳定默认值。 */
function progress(overrides: Partial<ProgressDTO> = {}): ProgressDTO {
  return {
    owner: 'tester',
    nodeRef: 'node-1',
    learningStatus: 'not-started',
    masteryScore: 0,
    masteryLevel: 0,
    confidenceLevel: 0,
    attemptCount: 0,
    correctCount: 0,
    incorrectCount: 0,
    correctStreak: 0,
    reviewCount: 0,
    onTimeReviews: 0,
    accuracy: 0,
    learningDurationMs: 0,
    importance: 0.5,
    intervalDays: 0,
    ease: 2.5,
    lastReviewedAt: null,
    nextReviewAt: null,
    masteryReasons: [],
    reviewReasons: [],
    masteryAlgorithm: '',
    schedulerVersion: '',
    updatedAt: '',
    ...overrides,
  };
}

const NOW = new Date('2026-06-01T12:00:00Z');
const DAY = 86_400_000;

describe('M5.5-G 五态视觉语义', () => {
  it('未学习 / 学习中 / 已掌握 三态各自映射，且标签齐全', () => {
    expect(learningVisual(undefined, NOW)).toBe('not-started');
    expect(learningVisual(progress({ learningStatus: 'not-started' }), NOW)).toBe('not-started');
    expect(learningVisual(progress({ learningStatus: 'learning', masteryScore: 0.6 }), NOW)).toBe('learning');
    expect(learningVisual(progress({ learningStatus: 'mastered', masteryScore: 0.9 }), NOW)).toBe('mastered');

    // 五个键必须都有中文标签，否则 UI 会出现空白徽标。
    for (const key of ['not-started', 'learning', 'mastered', 'weak', 'due'] as const) {
      expect(LEARNING_VISUAL_LABEL[key].length).toBeGreaterThan(0);
    }
  });

  it('薄弱覆盖学习中：掌握度低于阈值时显示金色而非青色', () => {
    const weak = progress({ learningStatus: 'learning', masteryScore: WEAK_THRESHOLD - 0.01 });
    expect(learningVisual(weak, NOW)).toBe('weak');
    // 恰好等于阈值不算薄弱（严格小于）。
    const edge = progress({ learningStatus: 'learning', masteryScore: WEAK_THRESHOLD });
    expect(learningVisual(edge, NOW)).toBe('learning');
  });

  it('待复习优先级最高：已逾期时即便已掌握也显示待复习', () => {
    const overdue = progress({
      learningStatus: 'mastered',
      masteryScore: 0.95,
      nextReviewAt: new Date(NOW.getTime() - 3 * DAY).toISOString(),
    });
    expect(isDue(overdue.nextReviewAt, NOW)).toBe(true);
    expect(learningVisual(overdue, NOW)).toBe('due');
  });

  it('未来才复习的已掌握节点保持稳定高亮，不误报待复习', () => {
    const future = progress({
      learningStatus: 'mastered',
      masteryScore: 0.9,
      nextReviewAt: new Date(NOW.getTime() + 5 * DAY).toISOString(),
    });
    expect(isDue(future.nextReviewAt, NOW)).toBe(false);
    expect(learningVisual(future, NOW)).toBe('mastered');
  });

  it('nextReviewAt 为 null 或空串时算到期（从未安排过复习）', () => {
    expect(isDue(null, NOW)).toBe(true);
    expect(isDue('', NOW)).toBe(true);
  });

  it('但视觉上未排过复习不算「待复习」：只认真实的过期时刻', () => {
    // 刚答完题、后端还没排复习的节点不应闪成脉冲待复习。
    const noPlan = progress({ learningStatus: 'learning', masteryScore: 0.6, nextReviewAt: null });
    expect(learningVisual(noPlan, NOW)).toBe('learning');

    // 真的过期了才进 due。
    const overdue = progress({
      learningStatus: 'learning',
      masteryScore: 0.6,
      nextReviewAt: new Date(NOW.getTime() - DAY).toISOString(),
    });
    expect(learningVisual(overdue, NOW)).toBe('due');
  });
});

describe('M5.5-A 导航状态机', () => {
  it('初始在城市层，无历史，镜头 idle，路径为 [city]', () => {
    expect(INITIAL_NAVIGATION.location.level).toBe('city');
    expect(INITIAL_NAVIGATION.history).toHaveLength(0);
    expect(INITIAL_NAVIGATION.camera.phase).toBe('idle');
    expect(INITIAL_NAVIGATION.routeIndex).toBe(-1);
    expect(locationTrail(INITIAL_NAVIGATION.location)).toEqual(['city']);
  });

  it('逐层进入累积层级与历史，返回只退一级', () => {
    let state: NavigationState = INITIAL_NAVIGATION;

    state = navigationReducer(state, { type: 'enter-district', districtId: 'sd-1' });
    expect(state.location.level).toBe('district');
    expect(state.history).toHaveLength(1);
    expect(locationTrail(state.location)).toEqual(['sd-1']);

    state = navigationReducer(state, {
      type: 'enter-building',
      districtId: 'sd-1',
      buildingId: 'sb-1',
    });
    state = navigationReducer(state, {
      type: 'enter-room',
      districtId: 'sd-1',
      buildingId: 'sb-1',
      roomId: 'room-a',
    });
    expect(state.location.level).toBe('room');
    expect(locationTrail(state.location)).toEqual(['sd-1', 'sb-1', 'room-a']);
    expect(state.history).toHaveLength(3);

    // 返回一次回到建筑层，不是直接回城市。
    state = navigationReducer(state, { type: 'back' });
    expect(state.location.level).toBe('building');
    expect(state.location.roomId).toBeUndefined();
    expect(state.history).toHaveLength(2);
  });

  it('同层级切换不压栈：城区 A → 城区 B 后返回仍回到城市', () => {
    let state: NavigationState = INITIAL_NAVIGATION;
    state = navigationReducer(state, { type: 'enter-district', districtId: 'sd-a' });
    const afterFirst = state.history.length;
    state = navigationReducer(state, { type: 'enter-district', districtId: 'sd-b' });
    // 同层级不追加历史，否则「返回」会在两个城区之间来回跳。
    expect(state.history).toHaveLength(afterFirst);

    state = navigationReducer(state, { type: 'back' });
    expect(state.location.level).toBe('city');
  });

  it('focus-city 回到全景并把镜头目标置空', () => {
    let state: NavigationState = INITIAL_NAVIGATION;
    state = navigationReducer(state, { type: 'enter-district', districtId: 'sd-1' });
    state = navigationReducer(state, {
      type: 'enter-building',
      districtId: 'sd-1',
      buildingId: 'sb-1',
    });

    state = navigationReducer(state, { type: 'focus-city' });
    expect(state.location.level).toBe('city');
    expect(state.location.districtId).toBeUndefined();
    // 回全景时镜头没有具体目标。
    expect(state.camera.target).toBeNull();
  });

  it('每次导航把镜头置 moving 并递增 commandSeq；过期回调被丢弃', () => {
    let state: NavigationState = INITIAL_NAVIGATION;
    state = navigationReducer(state, { type: 'enter-district', districtId: 'sd-1' });
    expect(state.camera.phase).toBe('moving');
    const firstSeq = state.camera.commandSeq;
    expect(firstSeq).toBeGreaterThan(0);

    // 连续导航：序号必须递增，否则 3D 层会以为是同一个命令而忽略。
    state = navigationReducer(state, {
      type: 'enter-building',
      districtId: 'sd-1',
      buildingId: 'sb-1',
    });
    expect(state.camera.commandSeq).toBeGreaterThan(firstSeq);

    // 落地通知带对的序号 → settled。
    state = navigationReducer(state, { type: 'camera-settled', commandSeq: state.camera.commandSeq });
    expect(state.camera.phase).toBe('settled');

    // 过期序号的落地通知不得覆盖新状态（这就是「可中断」的落点）。
    state = navigationReducer(state, { type: 'enter-room', districtId: 'sd-1', buildingId: 'sb-1', roomId: 'r' });
    const liveSeq = state.camera.commandSeq;
    state = navigationReducer(state, { type: 'camera-settled', commandSeq: liveSeq - 1 });
    expect(state.camera.phase).toBe('moving');
  });

  it('路线按 set-route 建立，route-next 前进且末站不越界', () => {
    let state: NavigationState = INITIAL_NAVIGATION;
    state = navigationReducer(state, { type: 'set-route', route: ['a', 'b', 'c'] });
    expect(state.route).toEqual(['a', 'b', 'c']);
    expect(state.routeIndex).toBe(0);
    expect(state.location.level).toBe('node');
    expect(state.location.nodeRef).toBe('a');

    state = navigationReducer(state, { type: 'route-next' });
    expect(state.routeIndex).toBe(1);
    expect(state.location.nodeRef).toBe('b');

    state = navigationReducer(state, { type: 'route-next' });
    expect(state.routeIndex).toBe(2);

    // 再前进：夹到末站，返回同一个 state（引用相等，不触发重渲染）。
    const before = state;
    state = navigationReducer(state, { type: 'route-next' });
    expect(state).toBe(before);
    expect(state.routeIndex).toBe(2);
  });

  it('空路线 route-next 是空操作', () => {
    const before = INITIAL_NAVIGATION;
    expect(navigationReducer(before, { type: 'route-next' })).toBe(before);
  });

  it('focus-node 写入 nodeRef 并保留 district 归属', () => {
    let state: NavigationState = INITIAL_NAVIGATION;
    state = navigationReducer(state, { type: 'enter-district', districtId: 'sd-1' });
    state = navigationReducer(state, { type: 'focus-node', nodeRef: 'n-9', districtId: 'sd-1' });
    expect(state.location.nodeRef).toBe('n-9');
    expect(state.location.districtId).toBe('sd-1');
    expect(state.location.level).toBe('node');
  });

  it('back 在历史为空时是空操作，不会崩', () => {
    const before = INITIAL_NAVIGATION;
    expect(navigationReducer(before, { type: 'back' })).toBe(before);
  });
});

describe('M5.5-H 提交幂等键', () => {
  it('每次调用产出不同 ID，长度满足后端 4..128 约束', () => {
    const a = newAttemptId();
    const b = newAttemptId();
    expect(a).not.toBe(b);
    expect(a.length).toBeGreaterThanOrEqual(4);
    expect(a.length).toBeLessThanOrEqual(128);
  });
});
