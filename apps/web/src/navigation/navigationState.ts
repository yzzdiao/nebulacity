/**
 * M5.5 Module A —— 空间导航状态机（纯函数层）。
 *
 * **为什么纯函数**：§五 第 1 项测试要求「空间导航状态」可验证。把状态迁移写成
 * `(state, action) => state`，就能不挂 React、不起浏览器、不碰 Three.js 地断言
 * 「进城区 → 进建筑 → 进房间 → 返回」每一步的 level 与 history，测试是确定性的。
 *
 * **导航状态 ≠ 学习状态**（§七 第 5 条）：
 * 这里只有「我在哪、我能去哪、我怎么回去」，一个字段都不涉及掌握度、答题、复习。
 * 学习状态在 `state/useLearning.ts` 里，两套 store 互不引用 —— 导航面板不会因为
 * 交卷而重渲染，学习面板也不会因为转镜头而重算。
 *
 * **镜头状态单列**：`camera` 与 `location` 分开存。镜头相位在一次飞行动画里会变
 * 很多次（idle → moving → settled），如果和 location 放同一个 store，每帧都会让
 * 订阅导航的所有组件重渲染。§三 A 明确要求避免这一点，所以 `camera` 只给一个小
 * 指示器订阅（见 `navigationStore.ts` 的 `subscribeCamera`）。
 */

/** 导航层级。由粗到细，`index` 越大越深，用于「能否进入」判断。 */
export type NavLevel = 'city' | 'district' | 'building' | 'room' | 'node';

export const NAV_LEVEL_ORDER: Record<NavLevel, number> = {
  city: 0,
  district: 1,
  building: 2,
  room: 3,
  node: 4,
};

/**
 * 一个可回放的位置。
 *
 * 全部字段可选，靠 `level` 决定哪些字段有意义 —— 这样「返回上一级」只要弹出
 * 栈顶并整体替换，不需要写「逐字段清空」的逻辑（那种写法必然漏字段）。
 */
export interface NavLocation {
  level: NavLevel;
  districtId?: string;
  buildingId?: string;
  roomId?: string;
  /** 知识点定位：`nodeRef` 是学习闭环的节点标识，与知识图谱同一套 ref。 */
  nodeRef?: string;
}

/** 镜头相位。`moving` 期间新的导航命令应当「打断并重起」，而不是排队。 */
export type CameraPhase = 'idle' | 'moving' | 'settled';

export interface CameraState {
  phase: CameraPhase;
  /** 单调递增的命令序号：连续点击产生新命令，旧命令的回调靠序号识别并丢弃。 */
  commandSeq: number;
  /** 这条命令要去哪。`null` = 回到全景。 */
  target: NavLocation | null;
}

export interface NavigationState {
  location: NavLocation;
  /** 历史栈，**不含当前**。返回 = 弹栈顶并设为 location。 */
  history: NavLocation[];
  camera: CameraState;
  /** 学习路线：一串 `nodeRef`，由学习面板注入，导航只负责按序定位。 */
  route: string[];
  /** 当前在路线中的位置，-1 = 不在路线上。 */
  routeIndex: number;
}

export type NavigationAction =
  | { type: 'focus-city' }
  | { type: 'enter-district'; districtId: string }
  | { type: 'enter-building'; districtId: string; buildingId: string }
  | { type: 'enter-room'; districtId: string; buildingId: string; roomId: string }
  | { type: 'focus-node'; nodeRef: string; districtId?: string; buildingId?: string; roomId?: string }
  | { type: 'back' }
  | { type: 'reset' }
  | { type: 'set-route'; route: string[]; startAt?: number }
  | { type: 'route-next' }
  | { type: 'route-prev' }
  | { type: 'camera-phase'; phase: CameraPhase }
  | { type: 'camera-settled'; commandSeq: number };

/** 历史栈上限：防止长时间漫游把内存堆满，也不让「返回」变成无限撤销。 */
export const HISTORY_LIMIT = 32;

export const INITIAL_NAVIGATION: NavigationState = {
  location: { level: 'city' },
  history: [],
  camera: { phase: 'idle', commandSeq: 0, target: null },
  route: [],
  routeIndex: -1,
};

/**
 * 压栈：只在**层级变化**时记录。
 *
 * 同层级切换（城区 A → 城区 B）不压栈，否则「返回」会在两个同级之间来回跳，
 * 而不是回到上一级 —— 那是浏览器的语义，不是空间导航的语义。
 */
function pushHistory(state: NavigationState, next: NavLocation): NavLocation[] {
  const prev = state.location;
  if (NAV_LEVEL_ORDER[next.level] <= NAV_LEVEL_ORDER[prev.level]) {
    return state.history;
  }
  const trimmed = state.history.slice(-(HISTORY_LIMIT - 1));
  return [...trimmed, prev];
}

/** 发出镜头命令：序号自增，相位回到 moving，目标即新位置。 */
function command(state: NavigationState, target: NavLocation | null): CameraState {
  return { phase: 'moving', commandSeq: state.camera.commandSeq + 1, target };
}

/** 定位到某个位置并同步发镜头命令（所有「进入/返回」动作的公共尾巴）。 */
function navigate(
  state: NavigationState,
  next: NavLocation,
  { record = true }: { record?: boolean } = {},
): NavigationState {
  return {
    ...state,
    location: next,
    history: record ? pushHistory(state, next) : state.history,
    camera: command(state, next.level === 'city' ? null : next),
  };
}

/**
 * 路线定位：按 `route[routeIndex]` 构造一个 `node` 位置。
 *
 * 只带 `nodeRef`，不猜它属于哪个城区/建筑 —— 归属由 `LearningSpace` 提供，
 * 导航层不复制那份数据（否则两处映射迟早不一致）。
 */
function routeLocation(route: string[], index: number): NavLocation | null {
  if (index < 0 || index >= route.length) return null;
  return { level: 'node', nodeRef: route[index] };
}

export function navigationReducer(
  state: NavigationState,
  action: NavigationAction,
): NavigationState {
  switch (action.type) {
    case 'focus-city':
      return navigate(state, { level: 'city' });

    case 'enter-district':
      return navigate(state, { level: 'district', districtId: action.districtId });

    case 'enter-building':
      return navigate(state, {
        level: 'building',
        districtId: action.districtId,
        buildingId: action.buildingId,
      });

    case 'enter-room':
      return navigate(state, {
        level: 'room',
        districtId: action.districtId,
        buildingId: action.buildingId,
        roomId: action.roomId,
      });

    case 'focus-node': {
      const next: NavLocation = { level: 'node', nodeRef: action.nodeRef };
      if (action.districtId) next.districtId = action.districtId;
      if (action.buildingId) next.buildingId = action.buildingId;
      if (action.roomId) next.roomId = action.roomId;
      return navigate(state, next);
    }

    case 'back': {
      if (state.history.length === 0) return state;
      const previous = state.history[state.history.length - 1];
      return {
        ...state,
        location: previous,
        history: state.history.slice(0, -1),
        // 返回也是导航：镜头要跟着回去，且不再压栈。
        camera: command(state, previous.level === 'city' ? null : previous),
      };
    }

    case 'reset':
      return INITIAL_NAVIGATION;

    case 'set-route': {
      const route = [...action.route];
      const index = route.length === 0 ? -1 : clampIndex(action.startAt ?? 0, route.length);
      const next = index >= 0 ? routeLocation(route, index) : null;
      const base: NavigationState = { ...state, route, routeIndex: index };
      return next ? navigate(base, next) : base;
    }

    case 'route-next': {
      if (state.route.length === 0) return state;
      const index = clampIndex(state.routeIndex + 1, state.route.length);
      if (index === state.routeIndex) return state;
      const next = routeLocation(state.route, index);
      if (!next) return state;
      return navigate({ ...state, routeIndex: index }, next);
    }

    case 'route-prev': {
      if (state.route.length === 0 || state.routeIndex <= 0) return state;
      const index = state.routeIndex - 1;
      const next = routeLocation(state.route, index);
      if (!next) return state;
      return navigate({ ...state, routeIndex: index }, next);
    }

    case 'camera-phase':
      if (state.camera.phase === action.phase) return state;
      return { ...state, camera: { ...state.camera, phase: action.phase } };

    case 'camera-settled':
      // 旧命令的回调迟到：序号对不上就丢弃，避免把「已经又起飞」的镜头标成 settled。
      if (action.commandSeq !== state.camera.commandSeq) return state;
      if (state.camera.phase === 'settled') return state;
      return { ...state, camera: { ...state.camera, phase: 'settled' } };

    default:
      return state;
  }
}

function clampIndex(value: number, length: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(length - 1, Math.trunc(value)));
}

/**
 * 当前位置的可读路径，形如 `记忆金穹 › 存档塔 › 第一层索引室`。
 *
 * 只用 id 拼，因为导航层没有名字 —— 名字属于数据层。UI 拿到 id 后自己去
 * `LearningSpace.units` 里换 label；这样导航层不持有任何业务文案。
 */
export function locationTrail(location: NavLocation): string[] {
  const trail: string[] = [];
  if (location.districtId) trail.push(location.districtId);
  if (location.buildingId) trail.push(location.buildingId);
  if (location.roomId) trail.push(location.roomId);
  if (location.nodeRef) trail.push(location.nodeRef);
  return trail.length > 0 ? trail : ['city'];
}

/** 当前层级能否「进入下一级」—— 决定 UI 上那几个按钮是否可点。 */
export function canDescend(location: NavLocation): boolean {
  return location.level !== 'node';
}

export function canGoBack(state: NavigationState): boolean {
  return state.history.length > 0;
}
