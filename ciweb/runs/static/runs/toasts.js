// Notifications ("Saved ...", errors, warnings) are shown as pop-ups fixed to the screen, so they are seen wherever the page is
// scrolled. The server still writes them inside #messages, where they are read without script; with script they move into one
// stack (#toasts) over the page. Good news (saved, done) fades after a few seconds; errors and warnings stay until they are closed.
// Pointing at a pop-up, or focusing it, holds it open.
(function () {
  var source = document.getElementById('messages');
  if (!source || !source.children.length) { return; }
  var SECONDS = 8;
  var LASTING = /(^|\s)(error|warning)(\s|$)/;

  var stack = document.createElement('div');
  stack.id = 'toasts';
  stack.className = 'toasts';
  stack.setAttribute('role', 'region');
  stack.setAttribute('aria-label', 'Notifications');

  Array.prototype.slice.call(source.children).forEach(function (flash) {
    var lasting = LASTING.test(flash.className);
    var timer = null;

    function remove() { if (flash.parentNode) { flash.parentNode.removeChild(flash); } }
    function dismiss() {
      clearTimeout(timer);
      flash.classList.add('leaving');
      setTimeout(remove, 250);
    }
    function start() { if (!lasting) { clearTimeout(timer); timer = setTimeout(dismiss, SECONDS * 1000); } }
    function hold() { clearTimeout(timer); }

    flash.classList.add('toast');
    flash.setAttribute('role', lasting ? 'alert' : 'status');
    var close = document.createElement('button');
    close.type = 'button';
    close.className = 'toast-close';
    close.setAttribute('aria-label', 'Close this message');
    close.textContent = '×';
    close.addEventListener('click', dismiss);
    flash.appendChild(close);
    flash.addEventListener('mouseenter', hold);
    flash.addEventListener('focusin', hold);
    flash.addEventListener('mouseleave', start);
    flash.addEventListener('focusout', start);
    stack.appendChild(flash);
    start();
  });

  document.body.appendChild(stack);
  if (source.parentNode) { source.parentNode.removeChild(source); }
})();
