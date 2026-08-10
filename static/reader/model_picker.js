/* 260810 Task 1.3：共用模型選擇器——把「用前綴在目錄裡挑最新一個匹配」這個
   邏輯從 templates/preferences.html 的 resolvePrefix() 與
   static/reader/read.html 的 rtResolvePrefix() 兩份幾乎逐字重複的複製品收斂成
   單一真相源。兩邊都已在 260810 修過同一個 :batch 誤選 bug（排序取最後一個時，
   OpenRouter 的 `:batch`／`:free`／`:extended` 等冒號後綴變體因為字母排序永遠
   排最後而被誤選成「最新版本」）——這裡是那個修好版本的正本，preferences.html／
   read.html 改成呼叫這裡，不再各自維護一份。

   純 script 標籤載入（不是模板、不含 Jinja 語法），供
   <script src="/static/reader/model_picker.js"> 直接引入。*/
(function (global) {
  // 候選池排除任何帶冒號後綴的變體 id（:batch/:free/:extended/…）——OpenRouter
  // 對同一個模型常常同時列出一般版跟這些變體，字母排序下冒號永遠排在後面，
  // 「取最後一個」原本會把 :batch 這種本站同步呼叫端根本打不通的非同步模式
  // 誤選成「最新版本」。這只影響「自動幫你選一個」的推薦卡／快速加入清單，
  // 使用者自己在完整清單裡搜尋瀏覽時，:free 這類正常能用的變體不受影響。
  function kosaResolveModelPrefix(models, prefix) {
    var matches = models.filter(function (m) {
      return m.id.indexOf(prefix) === 0 && m.id.indexOf(':') === -1;
    });
    if (!matches.length) return null;
    matches.sort(function (a, b) { return a.id.localeCompare(b.id); });
    return matches[matches.length - 1];
  }

  // 模型目錄——懶載入一次，記憶體內備忘（repeat calls 不重打 /ai-demo/api/models）。
  // 路徑跟 app/views_ai_demo.py 的 api_models 一致。
  var _catalog = null;
  var _loading = null;
  async function kosaLoadModelCatalog() {
    if (_catalog) return _catalog;
    if (_loading) return _loading;
    _loading = fetch('/ai-demo/api/models', { headers: { Accept: 'application/json' } })
      .then(function (r) { return r.ok ? r.json() : { models: [], sync: {} }; })
      .catch(function () { return { models: [], sync: {} }; })
      .then(function (d) { _catalog = d; _loading = null; return d; });
    return _loading;
  }

  // TODO（260810 Task 1.3，刻意留白）：preferences.html 的模型選擇器 UI
  // （推薦卡＋全列表＋搜尋／免費過濾，見 renderModelPicker()/renderList()）
  // 目前跟該頁面的其他 DOM（orCards/orList/orSearch/orFreeOnly 等具名元素、
  // setDefaultEngine() 的 /api/prefs 讀-改-寫邏輯）糾纏得比較深，這一輪只把
  // 「resolver 必須是單一正本」這個不可妥協的部分做完（見上方
  // kosaResolveModelPrefix），完整抽出整個 widget 是錦上添花，不是這輪的
  // 硬性要求。containerEl/opts 的介面形狀留給下一輪決定要不要做。
  function kosaModelPicker(containerEl, opts) {
    throw new Error('kosaModelPicker() 尚未實作——見本檔案開頭的 TODO 註解');
  }

  global.kosaResolveModelPrefix = kosaResolveModelPrefix;
  global.kosaLoadModelCatalog = kosaLoadModelCatalog;
  global.kosaModelPicker = kosaModelPicker;
})(window);
