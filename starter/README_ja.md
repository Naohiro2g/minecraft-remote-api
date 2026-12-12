# McRemote Python starter

この starter では、最初の接続によってブロック名の補完を獲得する変化を観察します。

PyPIからパッケージを導入した作業用projectで、サンプルを実行します。
導入する版と対応サーバーは、top-level [`README.md`](../README.md) で確認してください。
作業用projectを作る例:

```bash
uv init --python 3.13 mc-starter
cd mc-starter
uv add "minecraft-remote-api==2400.2.0"
```

このdirectoryの`.py`ファイルを作業用projectへコピーします。
接続設定と補完用の生成物をGit管理外にするため、[`.gitignore`](.gitignore)のルールを作業用projectの`.gitignore`へ追加します。
VS Codeで使う場合は`.vscode/`の設定もコピーできます。
公開版の更新や元の版への復帰は、[更新手順](../docs/update-rollback_ja.md)を参照してください。

## 1. 環境設定を用意する

```bash
cp param_mc_remote.template.py param_mc_remote.py
```

公開のマイクラ箱庭サーバー（`sb.mc-remote.com:25575`）を使う場合、コピー後の変更は不要です。別のサーバー（.NET箱庭やローカル環境など）や建築原点を使う場合だけ
`param_mc_remote.py` を編集します。このファイルは Git 管理外なので、同じプログラムを共有しても
ディレクトリごとの接続先は混ざりません。

## 2. 接続前を観察する

`hello.py` の次の行から、先頭の `#` と空白を一度だけ外します。

```python
from mc_constants import block
```

エディタの unresolved import 警告、`block.` の候補が出ないこと、実行すると
`ModuleNotFoundError` で止まることを確認します。確認後は、行をもう一度コメントに戻します。

## 3. Hello World を実行する

```bash
uv run python hello.py
```

初回は表示された pairing command をアプリ（マイクラアプリや Unity Webアプリなど）のチャットで実行します。接続に成功すると、chat に
メッセージが出て sea lantern が1個置かれ、同時に `mc_constants.py`・`mc_constants.pyi` と manifest が生成されます。
sea lanternはstarter座標`(5, 67, 5)`に残ります。不要になったら、接続済みのコードから
`mc.setBlock(5, 67, 5, "air")`を実行して除去してください。

## 4. 接続後を観察する

エディタを必要に応じて reload し、`with_completion.py` を開きます。今度は import が解決し、
`block.`、`block_state.`、`world_info.OVERWORLD.` の補完が出ます。

```bash
uv run python with_completion.py
```

共有PCなどで別のプレイヤーの保存済みトークンが残り `permission_denied` が出たときは、
`uv run mcremote forget <host:port>`（または `Minecraft.forget(host, port)`）で
ローカルのトークンを削除して再ペアリングしてください。

最初の sea lantern の隣に gold block が置かれます。補完用ファイルは接続先から得る一時生成物で、
この starter の `.gitignore` により commit されません。

この例はstarter座標`(6, 67, 5)`と`(7, 67, 5)`を変更したまま残します。観察後は、同じ
接続／build originでそれぞれを`air`へ戻せます。

## 5. 看板の読み書きを試す

```bash
uv run python sign.py
```

このconcept sampleは`world.setBlock`、`world.setSign`、`world.getSign`を使います。
starter座標`(8, 67, 5)`へstanding oak signを置き、front 4行を表示して読み返します。
Enterを押すか途中で中断すると、`finally`でその位置をairへ戻します。

- 実行mode: `DEBUG`（既定）
- 出力先: `REAL`
- world変更: 実行中だけsignを1個設置
- cleanup: `finally`で自動実行
- 利用API: `setBuildOrigin()`、`setBlock()`、`setSign()`、`getSign()`

## 6. 方向の操作と雷を試す

directionとlightningに対応するserverへ接続するよう、local
`param_mc_remote.py`を設定してから実行します。

```bash
uv run python direction_lightning.py
```

最初にpaired playerの現在方向を読み、`[1,2,3]`方向へ向けた後、元の方向を`finally`で
復元します。続いて`STRIKE`と正確に入力した場合だけ、starter座標`(10, 67, 5)`へfull
lightningを要求します。

- 実行mode: 通常request
- 出力先: `REAL`
- direction変更: paired playerのrotationだけ。一時変更後に復元
- lightning変更: damage、fire、copper、rod、entity変更が起こり得る
- cleanup: directionは自動復元。lightning副作用の一般的なrollbackはない
- 利用API: `getDirection()`、`setDirection()`、`strikeLightning()`
