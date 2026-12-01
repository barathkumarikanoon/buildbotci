// Unsaved changes on the repository form: leaving it by Cancel or by any link of the site asks first, in the warning dialog
// ("Keep editing", "Save changes" or "Discard changes"). Leaving by the browser's own back arrow, a refresh or closing the tab
// cannot show a page's own dialog: there the browser's standard "changes may not be saved" question is asked, but only when
// something was changed.
//
// What counts as a change: any value of the form that differs from when the page was drawn. The management fields of the branch
// table, the security token, the confirmation of a change of workers, and branch rows that are empty and new are not changes: they
// move when nothing was typed. A page that comes back from a failed or unconfirmed save (data-unsaved="1") starts as changed,
// because what it shows is not saved.
(function (root) {
  var IGNORED = /(^csrfmiddlewaretoken$)|(^confirm_workers$)|(^confirm_machine_file$)|(-(TOTAL|INITIAL|MIN_NUM|MAX_NUM)_FORMS$)/;

  // entries: [{name, type, value, checked, label}]  ->  {values: {name: value}, labels: {name: label}}
  function normalize(entries) {
    var emptyNew = {};
    entries.forEach(function (entry) {
      var match = /^(.*-\d+)-name$/.exec(entry.name);
      if (match && !String(entry.value).trim()) { emptyNew[match[1]] = true; }
    });
    entries.forEach(function (entry) {                     // a saved branch has an id: its row is never "empty and new"
      var match = /^(.*-\d+)-id$/.exec(entry.name);
      if (match && entry.value) { delete emptyNew[match[1]]; }
    });
    var values = {}, labels = {};
    entries.forEach(function (entry) {
      if (!entry.name || IGNORED.test(entry.name)) { return; }
      var row = /^(.*-\d+)-/.exec(entry.name);
      if (row && emptyNew[row[1]]) { return; }
      if (entry.type === 'checkbox') { values[entry.name] = entry.checked ? 'on' : ''; }
      else if (entry.type === 'radio') { if (entry.checked) { values[entry.name] = entry.value; } else if (!(entry.name in values)) { values[entry.name] = ''; } }
      else { values[entry.name] = String(entry.value); }
      labels[entry.name] = row ? 'Branches' : (entry.label || entry.name);
    });
    return { values: values, labels: labels };
  }

  // The labels of the fields that differ, each once, in page order.
  function changedLabels(before, after) {
    var found = [];
    var names = Object.keys(after.values);
    Object.keys(before.values).forEach(function (name) { if (names.indexOf(name) === -1) { names.push(name); } });
    names.forEach(function (name) {
      if ((before.values[name] || '') !== (after.values[name] || '')) {
        var label = after.labels[name] || before.labels[name] || name;
        if (found.indexOf(label) === -1) { found.push(label); }
      }
    });
    return found;
  }

  var api = { normalize: normalize, changedLabels: changedLabels };
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; }
  if (typeof document === 'undefined') { return; }
  root.ciUnsaved = api;

  var form = document.getElementById('repo-form');
  if (!form) { return; }

  function read() {
    return normalize(Array.prototype.map.call(form.elements, function (box) {
      var holder = box.closest ? box.closest('label.field') : null;
      var span = holder ? holder.querySelector('span') : null;
      return { name: box.name, type: box.type, value: box.value, checked: !!box.checked, label: span ? span.textContent.trim() : '' };
    }));
  }

  var baseline = read();
  var startsChanged = form.dataset.unsaved === '1' || !!document.getElementById('worker-change') || !!document.getElementById('machine-change');
  var submitting = false;      // the form is being sent: the page is leaving on purpose
  var leaving = false;         // "Discard changes" was chosen

  function changes() {
    var labels = changedLabels(baseline, read());
    return !labels.length && startsChanged ? ['the values shown, which were not saved'] : labels;
  }
  function dirty() { return changes().length > 0; }

  form.addEventListener('submit', function () { submitting = true; });

  window.addEventListener('beforeunload', function (event) {
    if (submitting || leaving || !dirty()) { return; }
    event.preventDefault();
    event.returnValue = '';
  });

  // Cancel, the sidebar, the title, any link that would leave this page.
  document.addEventListener('click', function (event) {
    var link = event.target.closest ? event.target.closest('a[href]') : null;
    if (!link || event.defaultPrevented || event.button > 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) { return; }
    var href = link.getAttribute('href');
    if (!href || href.charAt(0) === '#' || /^javascript:/i.test(href) || link.target === '_blank' || link.hasAttribute('download')) { return; }
    if (submitting || leaving || !dirty() || typeof window.ciConfirm !== 'function') { return; }
    event.preventDefault();
    var what = changes();
    window.ciConfirm({
      title: 'Leave without saving?',
      text: 'You changed the settings of this repository and have not saved them. If you leave now, the changes are lost.',
      items: what.length ? ['Changed: ' + what.join(', ')] : [],
      ok: 'Discard changes',
      cancel: 'Keep editing',
      tone: 'danger',
      alt: { text: 'Save changes', run: function () { form.requestSubmit(); } }          // the submit event marks the page as leaving
    }, function () { leaving = true; window.location.href = link.href; });
  }, true);
})(typeof window !== 'undefined' ? window : this);
