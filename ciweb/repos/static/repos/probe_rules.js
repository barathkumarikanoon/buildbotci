// Rules of the folder check on the repository form that are worth testing on their own.
(function (root) {
  // The Python that the folder check suggests goes into the box only when the box is empty, or still holds a value the form put
  // there itself (`auto`), and never when the box already holds the suggestion. The last part matters: putting the suggestion in
  // asks the server again, which suggests it again, and without it the page asked for ever while it was open.
  function adoptPython(current, auto, suggestion) {
    if (!suggestion || current === suggestion) { return null; }
    return (!current || current === auto) ? suggestion : null;
  }
  var api = { adoptPython: adoptPython };
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; }
  if (typeof root === 'object' && root) { root.ciProbeRules = api; }
})(typeof window !== 'undefined' ? window : this);
