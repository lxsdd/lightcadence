// Approximate screen colours only; not a calibrated optical prediction.
export const whiteTones=[
  {name:"Kerzenlicht",k:2000,hex:"#ffb35a"},
  {name:"Warmweiß",k:2700,hex:"#ffd19a"},
  {name:"Neutralweiß",k:4000,hex:"#fff0d9"},
  {name:"Tageslicht",k:5000,hex:"#f6f7ff"},
  {name:"Kühlweiß",k:6500,hex:"#d5e5ff"}
] as const;
export function whiteTone(k:number){
  return !Number.isFinite(k)?"Nicht gewählt":k<2400?"Kerzenlicht":k<3300?"Warmweiß":k<4500?"Neutralweiß":k<5700?"Tageslicht":"Kühlweiß";
}
export function whiteSwatch(k:number){
  if(!Number.isFinite(k))return "transparent";
  const n=Math.max(whiteTones[0].k,Math.min(whiteTones[4].k,k));
  const i=whiteTones.findIndex(t=>t.k>=n);
  if(i<=0)return whiteTones[0].hex;
  const a=whiteTones[i-1],b=whiteTones[i],v=(n-a.k)/(b.k-a.k);
  return "#"+[1,3,5].map(j=>Math.round(parseInt(a.hex.slice(j,j+2),16)*(1-v)+parseInt(b.hex.slice(j,j+2),16)*v).toString(16).padStart(2,"0")).join("");
}
