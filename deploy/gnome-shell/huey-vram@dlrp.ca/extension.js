import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

// Workstation alert bands, not firmware limits.
function thermalState(c) {
    if (!Number.isFinite(c) || c < 0 || c > 120)
        return {detail: 'GPU core temperature unavailable', badge: '', color: '#d0d0d0'};
    const base = 'GPU core · ' + c + '°C';
    if (c >= 80)
        return {detail: base + ' · Hot', badge: c + '°C', color: '#ff827c'};
    if (c >= 75)
        return {detail: base + ' · Warm', badge: c + '°C', color: '#ffd075'};
    return {detail: base, badge: '', color: '#d0d0d0'};
}

// HBM monitoring: one NVIDIA card on this i9.
function readHbm(output) {
    if (!/^\s*Attached GPUs\s*:\s*1\s*$/m.test(output))
        return {};
    const temp = /^\s*Memory Current Temp\s*:\s*(-?\d+)\s*C\s*$/m.exec(output);
    const max = /^\s*Memory Max Operating Temp\s*:\s*(\d+)\s*C\s*$/m.exec(output);
    return {temp: temp ? Number(temp[1]) : undefined, max: max ? Number(max[1]) : undefined};
}

function hbmState(temp, max) {
    if (!Number.isFinite(temp) || temp < 0 || temp > 120)
        return {detail: 'HBM temperature unavailable', badge: '', rank: 0, color: '#d0d0d0'};
    const limit = Number.isFinite(max) && max >= 60 && max <= 110 ? max : 85;
    const rank = temp >= 80 ? 2 : temp >= 75 ? 1 : 0;
    const detail = 'HBM · ' + temp + '°C' + ['', ' · Warm', ' · Hot'][rank] +
        (limit === max ? ' · max ' + max + '°C' : '');
    return {detail, badge: rank ? 'HBM ' + temp + '°C' : '', rank,
        color: ['#d0d0d0', '#ffd075', '#ff827c'][rank]};
}

// Compact Huey layout.
function modelView(m) {
    const known = m.data.state === 'on' || m.data.state === 'off';
    const action = !known && !m.busy && m.data.action ?
        (m.data.action === 'start' ? 'Start Ollama' : 'Retry') : '';
    const info = m.data.state === 'on' && !m.busy ?
        (/([0-9.]+ GiB) VRAM/.exec(m.data.label)?.[1] ?? '') : '';
    const detail = m.busy ? '' : m.notice ||
        (!known && action !== 'Start Ollama' && m.data.label !== 'Checking…' ? m.data.label : '');
    return {known, action, info, detail};
}

export default class HueyVram extends Extension {
    enable() {
        const session = this._session = {};
        this._indicator = new PanelMenu.Button(0, 'V100 VRAM', false);
        this._label = new St.Label({
            text: 'VRAM', y_align: Clutter.ActorAlign.CENTER,
            style: 'color: #86f986; font-family: monospace;',
        });
        const panelLabels = new St.BoxLayout({style: 'spacing: 7px;'});
        panelLabels.add_child(this._label);
        const track = new St.BoxLayout({y_align: Clutter.ActorAlign.CENTER, style: 'spacing: 2px;'});
        this._barCells = Array.from({length: 8}, () => {
            const cell = new St.Widget({style: 'width: 6px; height: 8px; border-radius: 2px; background-color: #325036;'});
            track.add_child(cell);
            return cell;
        });
        panelLabels.add_child(track);
        this._barPercent = new St.Label({
            text: '—', y_align: Clutter.ActorAlign.CENTER,
            style: 'color: #86f986; font-family: monospace; min-width: 30px;',
        });
        panelLabels.add_child(this._barPercent);
        this._heatBadge = new St.Label({
            text: '', visible: false, y_align: Clutter.ActorAlign.CENTER,
        });
        panelLabels.add_child(this._heatBadge);
        this._indicator.add_child(panelLabels);
        Main.panel.addToStatusArea(this.uuid, this._indicator, 0, 'right');

        const menu = this._indicator.menu;
        const header = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false});
        const column = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL, x_expand: true, style: 'spacing: 6px;',
        });
        const summary = new St.BoxLayout({x_expand: true, style: 'spacing: 16px;'});
        summary.add_child(new St.Label({text: 'Tesla V100', style: 'font-weight: bold;'}));
        this._capacity = new St.Label({text: 'Checking…', x_expand: true,
            x_align: Clutter.ActorAlign.END});
        summary.add_child(this._capacity);
        column.add_child(summary);
        const temps = new St.BoxLayout({x_expand: true, style: 'spacing: 16px;'});
        this._temperature = new St.Label({text: 'Core —'});
        this._memoryTemperature = new St.Label({text: 'HBM —', x_expand: true,
            x_align: Clutter.ActorAlign.END});
        temps.add_child(this._temperature);
        temps.add_child(this._memoryTemperature);
        column.add_child(temps);
        header.add_child(column);
        menu.addMenuItem(header);
        menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this._rows = {
            qwen: this._addModel(menu, 'qwen', 'Qwen 35B'),
            whisper: this._addModel(menu, 'whisper', 'Whisper large-v3'),
        };
        this._embeddingRow = new PopupMenu.PopupMenuItem('EmbeddingGemma',
            {reactive: false, can_focus: false});
        menu.addMenuItem(this._embeddingRow);
        this._renderModels();
        menu.connect('open-state-changed', (_menu, open) => {
            if (open) {
                this._refreshMemory();
                this._refreshModels();
            }
        });
        this._lastPoll = 0;
        this._lastHbm = 0;
        this._refreshHbm();
        this._refreshMemory();
        this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 2, () => {
            if (this._session !== session)
                return GLib.SOURCE_REMOVE;
            this._refreshMemory();
            this._refreshHbm();
            if (menu.isOpen && GLib.get_monotonic_time() - this._lastPoll >= 6_000_000)
                this._refreshModels();
            return GLib.SOURCE_CONTINUE;
        });
    }

    _addModel(menu, key, name) {
        const row = new PopupMenu.PopupSwitchMenuItem(name, false);
        const info = new St.Label({text: '', y_align: Clutter.ActorAlign.CENTER,
            style: 'font-size: 0.85em; color: #c4c4c4;'});
        row.insert_child_at_index(info, row.get_n_children() - 1);
        menu.addMenuItem(row);
        const retry = menu.addAction(name, () => {
            const m = this._rows[key];
            this._request(key, m.data.action === 'start' ? 'start' : 'status');
        });
        const retryText = new St.Label({text: '', x_expand: true,
            x_align: Clutter.ActorAlign.END, y_align: Clutter.ActorAlign.CENTER,
            style: 'color: #86f986; font-size: 0.9em;'});
        retry.add_child(retryText);
        const detail = new PopupMenu.PopupMenuItem('', {reactive: false, can_focus: false});
        detail.label.set_style('font-size: 0.85em;');
        menu.addMenuItem(detail);
        const m = {row, info, detail, retry, retryText, name,
            data: {state: 'unknown', label: 'Checking…'}};
        row.connect('toggled', (_row, on) => {
            if (m.syncing)
                return;
            const prior = m.data.state;
            this._renderModels(); // Undo GNOME’s optimistic visual flip.
            if (!this._mutation && !m.job &&
                ((on && prior === 'off') || (!on && prior === 'on')))
                this._request(key, on ? 'load' : 'unload');
        });
        return m;
    }

    _renderModels() {
        const qwen = this._rows.qwen.data;
        const present = Object.hasOwn(qwen, 'embedding_vram');
        const bytes = qwen.embedding_vram;
        this._embeddingRow.visible = present;
        if (present) {
            const label = bytes === 0 ? 'Loaded · no VRAM reported' :
                Number.isFinite(bytes) ? Math.round(bytes / 1048576) + ' MiB VRAM' :
                'Loaded · VRAM unknown';
            this._embeddingRow.label.text = 'EmbeddingGemma · ' + label;
        }
        for (const m of Object.values(this._rows)) {
            const view = modelView(m);
            m.syncing = true;
            try {
                m.row.setToggleState(m.data.state === 'on');
                m.row.setStatus(m.busy ?? (view.known ? null : '…'));
                m.row.setSensitive(view.known && !this._mutation && !m.job);
            } finally {
                m.syncing = false;
            }
            m.info.text = view.info;
            m.info.visible = Boolean(view.info);
            m.row.visible = !view.action;
            m.retry.visible = Boolean(view.action);
            m.retryText.text = view.action;
            m.retry.accessible_name = m.name + ': ' + view.action;
            m.retry.setSensitive(Boolean(view.action) && !this._mutation && !m.job);
            m.detail.label.text = view.detail;
            m.detail.visible = Boolean(view.detail);
        }
    }

    _refreshModels() {
        this._lastPoll = GLib.get_monotonic_time();
        if (!this._mutation)
            for (const key of Object.keys(this._rows))
                this._request(key, 'status');
    }

    _request(key, action) {
        const m = this._rows[key];
        if (m.job || this._mutation)
            return;
        const session = this._session;
        const mutating = action !== 'status';
        if (mutating) {
            this._mutation = key;
            m.busy = {load: 'Loading…', unload: 'Unloading…', start: 'Starting…'}[action];
            m.notice = '';
        }
        const finish = data => {
            if (this._session !== session)
                return;
            m.job = null;
            m.busy = null;
            if (mutating) {
                this._mutation = null;
                m.notice = data.notice ?? '';
                this._refreshMemory();
            }
            m.data = data;
            this._renderModels();
        };
        const unavailable = {state: 'unknown', label: 'Status unavailable', action: 'status'};
        try {
            const job = new Gio.Subprocess({
                argv: ['/usr/bin/python3', this.dir.get_child('panel-backend.py').get_path(), key, action],
                flags: Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE,
            });
            job.init(null);
            m.job = job;
            this._renderModels();
            job.communicate_utf8_async(null, null, (proc, res) => {
                if (this._session !== session)
                    return;
                let data = unavailable;
                try {
                    const [, stdout] = proc.communicate_utf8_finish(res);
                    if (proc.get_successful())
                        data = JSON.parse(stdout);
                } catch (_) {}
                finish(data);
            });
        } catch (_) {
            finish(unavailable);
        }
    }

    _displayMemory(used, total, tempC) {
        this._coreC = tempC;
        this._paintThermals();
        const ok = Number.isFinite(used) && Number.isFinite(total) && total > 0 && used >= 0;
        const ratio = ok ? Math.min(1, used / total) : 0;
        const full = Math.floor(ratio * this._barCells.length);
        this._barPercent.text = ok ? Math.round(100 * ratio) + '%' : '—';
        this._barCells.forEach((cell, i) => {
            cell.set_style('width: 6px; height: 8px; border-radius: 2px; background-color: ' +
                (i < full ? '#86f986' : '#325036') + ';');
        });
        this._capacity.text = ok ? (used/1024).toFixed(1) + ' / ' +
            (total/1024).toFixed(0) + ' GiB' : 'VRAM —';
    }

    _paintThermals() {
        const core = thermalState(this._coreC);
        const memory = hbmState(this._hbm?.temp, this._hbm?.max);
        this._temperature.text = core.detail.replace(/^GPU core · /, 'Core ').replace('GPU core temperature unavailable', 'Core —');
        this._temperature.set_style('color: ' + core.color + ';');
        this._memoryTemperature.text = (memory.rank ? memory.detail :
            memory.detail.replace(/ · max [0-9]+°C$/, '')).replace(/^HBM · /, 'HBM ').replace('HBM temperature unavailable', 'HBM —');
        this._memoryTemperature.set_style('color: ' + memory.color + ';');
        const coreRank = !core.badge ? 0 : this._coreC >= 80 ? 2 : 1;
        const heat = memory.rank > coreRank ? memory : core;
        this._heatBadge.text = heat.badge;
        this._heatBadge.set_style('color: ' + heat.color + '; font-weight: bold;');
        this._heatBadge.visible = Boolean(heat.badge);
    }

    _refreshHbm() {
        if (this._hbmJob)
            return;
        const session = this._session;
        const now = GLib.get_monotonic_time();
        if (this._lastHbm && now - this._lastHbm < 8_000_000)
            return;
        this._lastHbm = now;
        try {
            const job = Gio.Subprocess.new(['/usr/bin/timeout', '-k', '1s', '5s',
                '/usr/bin/nvidia-smi', '-q', '-d', 'TEMPERATURE'],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            this._hbmJob = job;
            job.communicate_utf8_async(null, null, (proc, res) => {
                if (this._session !== session)
                    return;
                this._hbmJob = null;
                this._hbm = {};
                try {
                    const [, stdout] = proc.communicate_utf8_finish(res);
                    if (proc.get_successful())
                        this._hbm = readHbm(stdout);
                } catch (_) {}
                this._paintThermals();
            });
        } catch (_) {
            this._hbmJob = null;
            this._hbm = {};
            this._paintThermals();
        }
    }

    _refreshMemory() {
        if (this._gpuJob)
            return;
        const session = this._session;
        try {
            const job = Gio.Subprocess.new(['/usr/bin/timeout', '-k', '1s', '4s', '/usr/bin/nvidia-smi',
                '--query-gpu=name,memory.used,memory.total,temperature.gpu', '--format=csv,noheader,nounits'],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            this._gpuJob = job;
            job.communicate_utf8_async(null, null, (proc, res) => {
                if (this._session !== session)
                    return;
                this._gpuJob = null;
                let used, total, tempC;
                try {
                    const [, stdout] = proc.communicate_utf8_finish(res);
                    const row = proc.get_successful() ? stdout.split('\n').find(s => s.includes('V100')) : null;
                    if (row)
                        [, used, total, tempC] = row.split(',').map(s => Number.parseFloat(s.trim()));
                } catch (_) {}
                this._displayMemory(used, total, tempC);
            });
        } catch (_) {
            this._gpuJob = null;
            this._displayMemory();
        }
    }

    disable() {
        this._session = null;
        if (this._timer)
            GLib.source_remove(this._timer);
        this._timer = 0;
        // Already requested actions can finish; their callbacks no longer touch GNOME actors.
        this._gpuJob = null;
        this._mutation = null;
        this._indicator?.destroy();
        this._heatBadge = this._temperature = this._memoryTemperature = null;
        this._barCells = this._barPercent = null;
        this._hbmJob = this._hbm = null;
        this._coreC = undefined;
        this._embeddingRow = null;
        this._indicator = this._label = this._rows = this._capacity = null;
    }
}
