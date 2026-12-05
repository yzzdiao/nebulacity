import type { DistrictBundle, DistrictId, DistrictMeta } from '@/types/city';

export interface DistrictPanelProps {
  activeId: DistrictId | 'core' | null;
  activeDistrict: DistrictId | null;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onPick: (id: DistrictId) => void;
  onOverview: () => void;
  /** 来自 Server State 的城区列表与元数据（DB 驱动） */
  districtList: DistrictBundle[];
  districts: Record<DistrictId, DistrictMeta>;
}

export function DistrictPanel({
  activeId,
  activeDistrict,
  collapsed,
  onToggleCollapse,
  onPick,
  onOverview,
  districtList,
  districts,
}: DistrictPanelProps) {
  const focused = activeDistrict ? districts[activeDistrict] : null;

  return (
    <aside className={`hud-panel hud-districts${collapsed ? ' is-collapsed' : ''}`}>
      <button
        className="hud-districts__toggle"
        onClick={onToggleCollapse}
        aria-label={collapsed ? '展开城区面板' : '收起城区面板'}
        title={collapsed ? '展开' : '收起'}
      >
        {collapsed ? '›' : '‹'}
      </button>

      {!collapsed && (
        <>
          <p className="hud-section-title">
            <span>Districts</span>
            <span>{districtList.length}</span>
          </p>
          {districtList.map((d) => (
            <div
              key={d.id}
              className="district-row"
              data-active={activeId === d.id}
              onClick={() => onPick(d.id)}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') onPick(d.id);
              }}
            >
              <span className="district-row__swatch" style={{ background: d.meta.accent }} />
              <span className="district-row__body">
                <span className="district-row__cn">{d.meta.cnName}</span>
                <span className="district-row__en">{d.meta.name}</span>
              </span>
              <span className="district-row__count">{d.buildings.length}</span>
            </div>
          ))}

          <button className="hud-districts__overview" onClick={onOverview}>
            <span>◎</span> RESTORE CITY VIEW
          </button>

          {focused && (
            <div className="district-intro" style={{ borderColor: focused.accent }}>
              <div className="district-intro__title" style={{ color: focused.accent }}>
                {focused.cnName}
              </div>
              <p>{focused.description}</p>
            </div>
          )}
        </>
      )}
    </aside>
  );
}
