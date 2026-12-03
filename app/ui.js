/* Small shared browser helpers for same-origin Workbench pages. */
window.WorkbenchUI = Object.freeze({
  $: selector => document.querySelector(selector),
  esc: value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char])),
  onScreen: () => !document.hidden && !(window.frameElement && window.frameElement.hidden),
  async api(path, body) {
    const response = await fetch(path, body === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || response.statusText);
    return result;
  },
  async downloadWorkbook(name, body) {
    const response = await fetch('/api/table-export', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error((await response.json()).error || response.statusText);
    const link = document.createElement('a');
    link.href = URL.createObjectURL(await response.blob());
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  },
  fill(select, values, selected, emptyLabel) {
    const options = values.map(value => new Option(value, value));
    if (emptyLabel !== undefined) options.unshift(new Option(emptyLabel, ''));
    select.replaceChildren(...options);
    select.value = selected ?? '';
  },
});
