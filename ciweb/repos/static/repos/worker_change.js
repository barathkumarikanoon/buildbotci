// Saving a repository would create or delete workers. The server did not save yet: it shows what would happen in the box
// #worker-change (readable and tickable without script). With script, the same text opens in the shared warning dialog;
// "yes" ticks the box, which carries the confirmation of exactly this change, and sends the form again.
(function () {
  var change = document.getElementById('worker-change');
  var tick = document.getElementById('confirm-workers');
  var form = tick ? tick.form : null;
  if (!change || !tick || !form) { return; }
  window.addEventListener('load', function () {
    if (typeof window.ciConfirm !== 'function') { return; }
    window.ciConfirm({
      title: document.getElementById('worker-change-title').textContent,
      text: document.getElementById('worker-change-text').textContent,
      items: Array.prototype.map.call(document.getElementById('worker-change-items').children, function (li) { return li.textContent; }),
      ok: change.dataset.ok,
      tone: change.dataset.tone
    }, function () { tick.checked = true; form.requestSubmit(); });
  });
})();
