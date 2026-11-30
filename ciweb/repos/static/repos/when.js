// A setting of a test suite type can apply to only one way of working (data-when="setting=value|value"): it is shown while that
// other setting has one of those values, and hidden otherwise. Hidden settings are still sent, so nothing is lost by switching back
// and forth. Without script every setting is shown.
(function (root) {
  // whenText: "opt_command_compare=golden|files", current: the value of that setting now -> whether to show
  function shows(whenText, current) {
    var parts = String(whenText).split('=');
    return parts.length === 2 && parts[1].split('|').indexOf(current) !== -1;
  }
  var api = { shows: shows };
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; }
  if (typeof document === 'undefined') { return; }
  root.ciWhen = api;

  var items = document.querySelectorAll('[data-when]');
  if (!items.length) { return; }
  function valueOf(name) {
    var found = document.getElementsByName(name);
    for (var i = 0; i < found.length; i++) {
      if (found[i].type === 'radio' ? found[i].checked : true) { return found[i].value; }
    }
    return '';
  }
  function update() {
    Array.prototype.forEach.call(items, function (item) {
      var show = shows(item.dataset.when, valueOf(item.dataset.when.split('=')[0]));
      if (item.hidden === show) { item.hidden = !show; }
    });
  }
  document.addEventListener('change', update);
  document.addEventListener('input', update);
  update();
})(typeof window !== 'undefined' ? window : this);
