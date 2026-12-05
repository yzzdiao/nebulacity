import type { DistrictBundle } from '@/types/city';

export function Legend({ districtList }: { districtList: DistrictBundle[] }) {
  return (
    <div className="hud-legend">
      {districtList.map((d) => (
        <div className="hud-legend__row" key={d.id}>
          <span className="hud-legend__dot" style={{ background: d.meta.accent, boxShadow: `0 0 8px ${d.meta.accent}` }} />
          {d.meta.cnName}
        </div>
      ))}
    </div>
  );
}
