Anki 是一款开源的记忆卡片软件，核心是**间隔重复**：在你快要忘记某张卡之前恰好把它推到眼前，让复习的时间都花在刀刃上。这份教程带你走一遍：安装 Anki、导入两副现成的梵语牌组，并装上 **HyperTTS**——一个文本转语音插件，让卡片把梵语朗读出来。上面的视频用泰语演示了同样的步骤。

## 1. 下载与安装

从官网 [apps.ankiweb.net](https://apps.ankiweb.net/) 下载对应你系统的 Anki。桌面版在 Windows、macOS、Linux 上都免费；AnkiDroid（安卓）免费，AnkiMobile（iOS）是付费的配套版。装好并打开——全新安装后只有一个空的 **Default** 牌组。

![Anki 官方下载页](/static/img/tools/anki/01-download.png)

想让进度在多设备间同步的话，注册一个免费的 **AnkiWeb** 账号，在顶栏的 **Sync** 按钮登录即可。

## 2. 导入梵语牌组

这份教程用两副牌组：**A Sanskrit Primer**（词汇与语法，取材自 Perry 的经典教材 *A Sanskrit Primer*）和 **Sanskrit Pronunciation**（发音专项）。下载 `.apkg` 文档——[A Sanskrit Primer.apkg](/static/files/sanskrit-primer.apkg) 和 [Sanskrit Pronunciation.apkg](/static/files/sanskrit-pronunciation.apkg)——存到电脑上。

在 Anki 里选 **File ▸ Import**（或者直接双击某个 `.apkg` 文档）并选中它——两副都这样导一遍。它们会出现在你的牌组列表里，可以开始学了。

![Anki 里的 Import File，两个 .apkg 牌组已备好选取](/static/img/tools/anki/02-import.png)

两副都导入后，牌组列表里就会出现 **Sanskrit Primer** 和 **Sanskrit Pronunciation**，跟你已有的其他牌组排在一起。

![导入后的牌组列表，旁边是复习设置面板](/static/img/tools/anki/03-decklist-options.png)

## 3. 安装 HyperTTS 插件

Anki 靠插件把文本读出来。**HyperTTS**——出自知名插件 AwesomeTTS 同一位开发者之手——是个不错的选择：它接入云端语音服务（Google Cloud、Microsoft Azure、Amazon Polly、Forvo、Naver 等），其中好几家都有免费额度。

打开 **Tools ▸ Add-ons ▸ Get Add-ons…**，粘进下面这个代码，点 OK：

```
111623432
```

按提示重启 Anki。（如果这个代码将来失效，改到 [ankiweb.net/shared/addons](https://ankiweb.net/shared/addons) 搜「HyperTTS」即可。）

## 4. 配置嗓音、生成音频

在 **Browse** 窗口里打开一张卡，选中存放梵语词的那个字段，打开 HyperTTS 的 **Add Audio** 面板。挑一个 **Service**（比如 Azure 或 Google Cloud）和一个 **Voice**——专门的天城体／梵语嗓音很少见，可能得多试几个；有些学习者发现用印地语（Hindi）嗓音凑合着念也能用。用 **Play Audio Sample** 试听，满意后应用，就能给牌组批量生成音频。

![HyperTTS 的 Add Audio 面板，含语音、语言、服务筛选](/static/img/tools/anki/04-hypertts-panel.png)

## 5. 附赠：用 AnkiMorphs 调节个人化学习量

视频里还装了 **AnkiMorphs**，一个配套插件，按每个词「认识程度」和「重要程度」重新排序、控制卡片节奏——便于把每天的新卡量和复习量调到现实可行的范围。装法一样，代码是：

```
472573498
```

装好后，在牌组的 **Options** 里调 **Daily Limits**（每日新卡/复习上限）、**New Cards**（新卡插入顺序）和 **Lapses**（包括卡片何时该被暂停）。

## 6. 开始学

都配好后，点 **Study Now**，对每张卡的回忆情况打分（Again／Hard／Good／Easy），Anki 就替你排好下次复习的时间。每天，把它推到你面前的卡过一遍就好。

到这里就配好了——你有了一副会按最优节奏自我复习、还会把每个词念出来的梵语牌组。想了解更多，看 [Anki 手册](https://docs.ankiweb.net/)。若你更爱在浏览器里学，站上内置的**生词本**是同类的在线工具。
