/* Shared feedback and explicit, source-validated navigation through the hub. */
(() => {
  if(window.parent===window)return;
  const parentOrigin=document.referrer?new URL(document.referrer).origin:location.origin;
  window.addEventListener('message',event=>{
    if(event.source!==window.parent || event.origin!==parentOrigin || event.data?.type!=='workbench-theme')return;
    if(!['light','black-gold'].includes(event.data.theme))return;
    const root=document.documentElement;
    if(!root.dataset.theme){
      root.dataset.themeInitial='true';
      requestAnimationFrame(()=>requestAnimationFrame(()=>delete root.dataset.themeInitial));
    }
    root.dataset.theme=event.data.theme;
  });
  window.parent.postMessage({type:'workbench-theme-ready'},parentOrigin);
  const nativeFetch = window.fetch.bind(window);
  function notify(state, text) {
    if (window.parent !== window) window.parent.postMessage({type:'workbench-status', state, text}, '*');
  }
  window.fetch = async (input, options) => {
    const mutation = options && ['POST','PUT','DELETE'].includes(options.method);
    const url = String(input);
    const choosing = /browse/.test(url);
    if (mutation) notify('saving', choosing ? '正在选择文件…' : '正在处理…');
    try {
      const response = await nativeFetch(input, options);
      if (!response.ok) {
        const error = await response.clone().json().catch(() => ({}));
        notify('error', error.error || '操作失败，请刷新后重试。');
      } else {
        notify('ready', mutation ? (choosing ? '文件选择完成' : '操作成功') : '已同步');
      }
      return response;
    } catch (error) {
      notify('error', '连接失败，请检查共享目录后重试。');
      throw error;
    }
  };
  // Route every existing shared-settings entry through the same page.
  document.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (button && button.textContent.trim() === '共享设置') {
      event.preventDefault();event.stopImmediatePropagation();
      window.parent.postMessage({type:'workbench-open',panel:'settings'}, '*');
    }
  }, true);
})();
