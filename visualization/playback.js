function playback(map, layer, [geometry, frames]) {
    map.eachLayer(streets => {
        if (!(streets instanceof L.TileLayer)) return;
        const warning = L.control({position: 'topleft'});
        const message = L.DomUtil.create('div');
        message.style.cssText = 'background:white;padding:8px;max-width:220px';
        message.innerHTML = 'Street map failed to load. <button>Retry</button><br>'
            + 'If this continues, open the exported map.html in a browser.';
        L.DomEvent.disableClickPropagation(message);
        warning.onAdd = () => message;
        const showWarning = () => {
            if (!message.isConnected) warning.addTo(map);
        };
        streets.on('tileerror', showWarning);
        if ([...streets.getContainer().querySelectorAll('img')].some(i => i.complete && !i.naturalWidth)) {
            showWarning();
        }
        message.querySelector('button').onclick = () => {
            warning.remove();
            streets.redraw();
        };
    });
    const control = L.control({position: 'bottomleft'});
    const box = L.DomUtil.create('div');
    box.style.cssText = 'background:white;padding:12px;border-radius:8px;width:min(440px,85vw);box-shadow:0 1px 9px #0003';
    box.innerHTML = `
        <b></b><br><output></output>
        <input type="range" aria-label="Snapshot" style="width:100%" min="0" value="0">
        <button aria-label="Previous snapshot">&lt;</button>
        <button>Play</button>
        <button aria-label="Next snapshot">&gt;</button>
        <select aria-label="Playback speed">
          <option value="1">1 hour/sec</option><option value="4">4 hours/sec</option>
          <option value="12">12 hours/sec</option>
        </select>
        <br><label><input type="checkbox" checked> <span style="color:#b42318">Unplanned</span></label>
        <label><input type="checkbox" checked> <span style="color:#175cd3">Planned</span></label>`;
    control.onAdd = () => box;
    L.DomEvent.disableClickPropagation(box);
    L.DomEvent.disableScrollPropagation(box);
    const slider = box.querySelector('input');
    const [prev, play, next] = box.querySelectorAll('button');
    const speed = box.querySelector('select');
    const types = box.querySelectorAll('input[type=checkbox]');
    slider.max = frames.length - 1;
    slider.value = Math.max(0, frames.findIndex(f => f[2].length));
    const active = new Map();
    let timer;

    function show(index) {
        const [date, , reports] = frames[index];
        slider.value = index;
        prev.disabled = index === 0;
        next.disabled = index === frames.length - 1;
        const visible = new Set();
        let customers = 0;
        for (const [shape, id, city, count, planned, start] of reports) {
            if (!types[Number(planned)].checked) continue;
            const key = `${shape}:${id}:${planned}`;
            visible.add(key);
            customers += count;
            if (!active.has(key)) {
                const color = planned ? '#175cd3' : '#b42318';
                const popup = document.createElement('div');
                const outline = L.geoJSON(geometry[shape], {
                    style: {color, weight: 2, fillOpacity: 0.45}
                }).bindPopup(popup).addTo(layer);
                active.set(key, {outline, popup});
            }
            const record = active.get(key);
            if (record.count !== count || record.start !== start || record.city !== city) {
                record.popup.textContent = `${city} | ${id} | ${planned ? 'Planned' : 'Unplanned'}`
                    + ` | ${count.toLocaleString()} customers | PSE start: ${start || 'unknown'}`;
                Object.assign(record, {count, start, city});
            }
        }
        for (const [key, record] of active) {
            if (!visible.has(key)) {
                layer.removeLayer(record.outline);
                active.delete(key);
            }
        }
        box.querySelector('b').textContent = date;
        box.querySelector('output').textContent =
            `${customers.toLocaleString()} customers | ${visible.size} active records`;
    }

    function pause() {
        clearTimeout(timer);
        play.textContent = 'Play';
    }
    function schedule() {
        const i = slider.valueAsNumber;
        if (next.disabled) return pause();
        const seconds = frames[i + 1][1] - frames[i][1];
        timer = setTimeout(() => {
            show(i + 1);
            schedule();
        }, seconds * 1000 / (3600 * Number(speed.value)));
    }
    function seek(index) {
        pause();
        show(index);
    }
    play.onclick = () => {
        if (play.textContent === 'Pause') return pause();
        if (next.disabled) show(0);
        play.textContent = 'Pause';
        schedule();
    };
    slider.oninput = () => seek(slider.valueAsNumber);
    prev.onclick = () => seek(slider.valueAsNumber - 1);
    next.onclick = () => seek(slider.valueAsNumber + 1);
    speed.onchange = () => {
        if (play.textContent === 'Pause') {
            clearTimeout(timer);
            schedule();
        }
    };
    types.forEach((input, i) => {
        input.checked = frames.some(f => f[2].some(r => Number(r[4]) === i));
        input.disabled = !input.checked;
        input.onchange = () => show(slider.valueAsNumber);
    });
    const legend = document.querySelector('.outage-legend');
    layer.on('add', () => {
        legend.hidden = true;
        control.addTo(map);
        show(slider.valueAsNumber);
    });
    layer.on('remove', () => {
        pause();
        control.remove();
        legend.hidden = false;
    });
}
