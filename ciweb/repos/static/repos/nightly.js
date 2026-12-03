// Nightly runs on the repository form: says in words what each branch will do, and keeps saying it as the switches change.
//
// The rules (the same as the master applies, hub/repos.py: scheduled_branches and branch_cron):
//   - a branch is tested by itself only when the repository's nightly switch is on AND the branch has "Every night" on;
//   - its time is its own hour and minute when it has them, else the repository's default (each part on its own);
//   - a branch with "Every night" off is tested only when somebody runs it. It never falls back to the default time.
(function (root) {
  function pad(value) { return ('0' + value).slice(-2); }

  // 21 and 0 -> "21:00"; cron syntax such as 6,18 or */6 is shown as it was typed.
  function timeText(hour, minute) {
    hour = (hour || '').trim();
    minute = (minute || '').trim();
    if (/^\d{1,2}$/.test(hour) && /^\d{1,2}$/.test(minute)) { return pad(hour) + ':' + pad(minute); }
    return 'hour ' + (hour || '?') + ', minute ' + (minute || '?');
  }

  // state: {on, hour, minute, branches: [{name, nightly, hour, minute}]}  ->  {notes: one sentence per branch, summary}
  function describe(state) {
    var notes = [], timed = [], manual = [];
    state.branches.forEach(function (branch) {
      var ownHour = (branch.hour || '').trim(), ownMinute = (branch.minute || '').trim();
      var when = timeText(ownHour !== '' ? ownHour : state.hour, ownMinute !== '' ? ownMinute : state.minute);
      if (!state.on) {
        notes.push('Nightly runs are switched off for this repository.');
      } else if (!branch.nightly) {
        notes.push('Tested only when someone runs it.');
        manual.push(branch.name);
      } else {
        notes.push('Tested by itself at ' + when + (ownHour === '' && ownMinute === '' ? ' (the default time).' : '.'));
        timed.push(branch.name + ' at ' + when);
      }
    });
    var summary = '';
    if (!state.branches.length) {
      summary = '';
    } else if (!state.on) {
      summary = 'Nightly runs are switched off for this repository, so no branch is tested by itself. People can still run tests on any branch.';
    } else if (!timed.length) {
      summary = 'No branch has Every night switched on, so nothing is tested by itself. Switch it on for the branches that should be.';
    } else {
      summary = 'Tested by itself, when they have new commits: ' + timed.join('; ') + '.';
      if (manual.length) { summary += ' Tested only when someone runs them: ' + manual.join(', ') + '.'; }
    }
    return { notes: notes, summary: summary };
  }

  var api = { describe: describe, timeText: timeText };
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; }
  if (typeof document === 'undefined') { return; }
  root.ciNightly = api;

  var table = document.getElementById('branch-rows');
  var master = document.getElementById('id_schedule');
  var hour = document.getElementById('id_cron_hour');
  var minute = document.getElementById('id_cron_minute');
  var summary = document.getElementById('nightly-summary');
  if (!table || !master || !hour || !minute) { return; }
  var body = table.querySelector('tbody');

  function value(row, suffix) {
    var box = row.querySelector('input[name$="-' + suffix + '"]');
    return box ? box.value : '';
  }
  function liveRows() {
    return Array.prototype.filter.call(body.querySelectorAll('tr.branch-row'), function (row) {
      return !row.hidden && !row.classList.contains('removed') && value(row, 'name').trim() !== '';
    });
  }
  // Written only when different, so that the observer below settles after one more pass instead of looping.
  function setText(node, text) { if (node && node.textContent !== text) { node.textContent = text; } }

  function update() {
    var rows = liveRows();
    var result = describe({
      on: master.checked, hour: hour.value, minute: minute.value,
      branches: rows.map(function (row) {
        var box = row.querySelector('input[name$="-scheduled"]');
        return { name: value(row, 'name').trim(), nightly: !!(box && box.checked), hour: value(row, 'cron_hour'), minute: value(row, 'cron_minute') };
      })
    });
    rows.forEach(function (row, index) {
      var box = row.querySelector('input[name$="-scheduled"]');
      var off = !master.checked || !(box && box.checked);
      if (row.classList.contains('nightly-off') !== off) { row.classList.toggle('nightly-off', off); }
      setText(row.querySelector('.row-note'), result.notes[index]);
    });
    Array.prototype.forEach.call(body.querySelectorAll('tr.branch-row'), function (row) {
      if (rows.indexOf(row) === -1) { setText(row.querySelector('.row-note'), ''); }
    });
    if (summary) {
      setText(summary, result.summary);
      summary.hidden = !result.summary;
    }
  }

  var form = table.closest('form') || document;
  form.addEventListener('input', update);
  form.addEventListener('change', update);
  // rows are added, struck out and removed by the form's own script, also after a dialog was answered: watch them
  new MutationObserver(update).observe(body, { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'hidden'] });
  update();
})(typeof window !== 'undefined' ? window : this);
