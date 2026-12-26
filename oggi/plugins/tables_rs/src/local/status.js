const cards = Array.from(document.querySelectorAll('article'));
const scope = $('#scope'), mode = $('#mode'), query = $('#query');
for (const menu of [scope,mode]) {
    const counts = new Map();
    for (const card of cards) {
        const value = card.dataset[menu.id];
        counts.set(value,(counts.get(value)||0)+1);
    }
    for (const [key,count] of counts) menu.add(new Option(key+' · '+count,key));
    menu.onchange = filterCards;
}
function filterCards() {
    const term = query.value.trim().toLocaleLowerCase();
    let shown = 0;
    for (const card of cards) {
        card.hidden = (scope.value && card.dataset.scope !== scope.value) ||
            (mode.value && card.dataset.mode !== mode.value) ||
            !card.textContent.toLocaleLowerCase().includes(term);
        if (!card.hidden) shown++;
    }
    $('#matches').textContent = '显示 ' + shown + ' 项';
}
$('#clear').onclick = () => { scope.value = mode.value = query.value = ''; filterCards(); };
query.oninput = filterCards;
filterCards();
