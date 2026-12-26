function direction(i){
 const m=details[i],id=segments[pick.selectedIndex][0]
 return m&&Object.hasOwn(m,id)?m[id]:null
}
function directionText(i){
 const d=direction(i)
 return d?names[i]+' / '+d[0]+(d[1]?' ← ':' → ')+d[2]+' 块'+(d[3]?'（并列）':''):names[i]
}
const left=170
