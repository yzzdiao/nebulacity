import { CITY_STATS } from '@/data/cityData';

export function BrandHeader() {
  return (
    <header className="hud-panel hud-brand">
      <div className="hud-brand__eyebrow">
        <span className="hud-brand__dot" />
        AI ENGINEERING PLANET
      </div>
      <h1 className="hud-brand__title">AGENT CITY</h1>
      <div className="hud-brand__sub">
        {CITY_STATS.districtCount} DISTRICTS · {CITY_STATS.buildingCount} STRUCTURES
      </div>
    </header>
  );
}
