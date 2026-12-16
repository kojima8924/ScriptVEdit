# 領域の方針: 音（BGM の区間・区切りの無音・点検）
全体の方針は README.md、領域をまたぐ決まりは README.md の §5（T1〜T30）が正。

## 1. ねらい
結論: 足す公開名は AudioEffect **`mute(start, end=None, *, db=None, fade=2.0, back=1.0)`** と、実測の点検の入口 **`p.audit(source="out.mp4")`** の2つ。`mute` の時刻は最初から数値・アンカー名・Cue を受ける（README §5 T2）。

- **新しい点**: 音量の谷（無音か dB の段）をタイムラインと語の時刻で書ける。今の `avolume` の式は Object の中の秒で、`@` を動かすとずれる。
- **他の道具に無い点**: ①無音が「語の X 秒前」に着地する（カメラと同じ Cue）。②BGM と前景を本レンダと同じ音声グラフで別々に測り、語りの下で BGM が何 dB 下かを時刻つきで返す。
- **利用者**: 章の終わり・結論の一文の前で曲を外すのが1行になる。BGM は断片と式の折れ線から、曲ごとに1 Object になる。

## 2. 書き方
```python
anchor("答え", at=say.at("答えは"))   # 語りのレイヤー: 語の時刻を名前で外へ

# BGM のレイヤー（別レイヤーはアンカー名か cue() で引く）
bgm = Object(asset("bgm/a.mp3")) <= loop(crossfade=2) & avolume(0.25)
bgm <= mute("evidence.start", "evidence.end")      # 外す区間
bgm <= mute(cue("ch2.start") - 1.5, "ch2.start", fade=2.5, back=0)  # 消える → 無音1.5秒 → 頭で戻る
bgm <= mute(cue("答え") - 0.8, fade=3)             # 語の0.8秒前に無音。戻さない
bgm <= mute(120.0, 150.0, db=-6, fade=1.5, back=1.5)  # 段: この間だけ 6 dB 下げる

# main: 書き出した後に測る
p.render("out.mp4")
findings = p.audit(source="out.mp4")   # 計画の点検＋音の実測
```

## 3. ふるまいの決まり
**mute**
- **時刻**: start / end は数値（タイムライン秒）・アンカー名（str）・Cue。ほかは TypeError。構築時に `timeline._require_when` で検証し、`_resolve_anchors` の後に `timeline._abs_seconds`（T2・T28）で解く。未定義のアンカーは土台と同じ RuntimeError。
- **区間 [start, end] は db まで下がりきった状態**。fade（秒）は start の手前で下げ終え、back（秒）は end から戻す。`end=None` は Object の終わりまで（曲を止める。back は使わない）。
- **db**: None は無音（倍率 0）。数値は 0 以下。fade / back は 0〜3600 で、0 は 10ms のランプ。曲線は振幅の直線だけ。
- **いくつでも重ねられ、全体は各区間の倍率の最小**（`_SINGLE_AUDIO_EFFECTS` に入れない）。境目を共有する段（前の end ＝ 次の start）は単調につながる。間が短く戻りきらなければ V 字のまま。
- 曲の位置は下げている間も進む。`avolume` とは積。`duck_under` と併用できる（順: avolume → adelay → mute → 形式統一 → sidechain）。頭のフェードは既存の `avolume(clip(elapsed()/1.5, 0, 1))`、`loop` の出は `mute(bgm.end, fade=2)`。
- **エラー**（ValueError）: 構築時 = 負か非有限の fade / back、db > 0（`avolume` を案内）、両方が数値で end ≤ start。解いた後（dry_run でも）= end ≤ start、ランプを含めても Object の鳴る窓に掛からない。連結（`audio_sequence` など）へ渡す音声は、既存の「AudioEffect つきは拒否」で止まる。

**計画の点検（`p.audit()`）**: 新しい code は無い。BGM 役 ＝「`duck_under`・`loop`・`mute` のどれかを持つ音声」。`audio-overlap-no-duck` は無音（db=None）の区間を鳴っていないと数え、`bgm-too-short` は実尺より後ろの窓が全部その区間なら出さない。

**実測の点検（`p.audit(source=)`）**
- `Project.audit(*, strict=False, quiet=False, source=None)`。`source=None`・dry_run・`render(strict=True)` は**測定の JSON を読まず ffmpeg も起動しない**（JSON の有無で指摘が変わらない）。
- source を渡すと、計画の点検の後に ①source の音声を流して統合・true peak・LRA を読む（毎回）②系列（BGM 役の合計と前景の合計）のコマごとの M を読むか測る（キャッシュ）。`strict=True` は実測の warning でも止まる。
- source が無い → FileNotFoundError。音声ストリームが無い → ValueError。系列の測定の入力（チェックポイントなど）が無い → RuntimeError で「先に render する」と案内。

| code | 級 | 条件 | 足すキー |
|---|---|---|---|
| `bgm-under-voice` | warning | 前景も BGM も鳴るコマの「前景 M − BGM M」の中央値 < 6 | `start`・`end`（差が最小の 10 秒）、`ref`（BGM 役が1つのとき）、`data`（`value`・`limit`・`p10`・`p90`） |
| `loudness-range` | info | source の LRA > 10 LU | `data`（`value`・`limit`） |
| `audio-balance` | info | まとめ1件（必ず出る） | `data`（統合・true peak・LRA・`bed_ratio`・差の中央値と P10・P90） |

- コマは 0.1 秒（先頭 0.4 秒は除く）。前景が鳴る ＝ 前景 M ≥ R − 20 LU、BGM が鳴る ＝ BGM M ≥ R − 50 LU（R は前景 M の P95。正規化の前を測るので絶対値で切らない）。`bed_ratio` は前景が鳴るコマのうち BGM も鳴る割合。
- BGM 役か前景の無い Project は `bgm-under-voice` を出さない。source の尺が総尺と 0.5 秒以上違えば `audio-balance` の文に書く。しきい値は `configure(audit={"bgm_under_voice": 6, "lra_max": 10})`（変えても測り直さない）。

## 4. 中の作り
**M1（mute）**
- `audio.py`: `mute()`（検証して `AudioEffect("mute", …)`。Cue は params にそのまま持つ）。
- `filters/audio.py`（`timeline` を先頭 import。SCC の外 → 中）
  - `_mute_regions(project, obj)` → タイムライン秒の `[(a, b|None, g, fade, back)]`（解く・検証・並べ替え）。**フィルタ・audit・viz がこの1関数を呼ぶ**。
  - `_build_mute_filters(project, obj)` → `["asetpts=N/SR/TB", "aeval='val(ch)*(式)':c=same"]`（区間が無ければ空）。区間ごとの倍率は `g+(1-g)*clip(max((a-t)/fade\,(t-b)/back)\,0\,1)`（`end=None` は `(a-t)/fade` だけ）。式は効く範囲の端で時間を割った `if(lt(t,境目))` の二分木で、各小区間に効く区間の項だけの `min` を置く。aeval は標本ごとに評価し初期化時に評価しないので、`_VOLUME_T_EXPR`・`_VOLUME_EXPR_FRAMING`（CLAUDE.md §4.8〜4.9）は通さない。数値は小数6桁の固定小数。volume（eval=frame）にしなかった理由は §8 の「M1 の結果」。
  - `audit.py` から `_is_backdrop`（→ `_is_bed`。mute を足す）・`_sounding_intervals`・`_audio_window`・`_has_time_shift` を移す。`_sounding_intervals` は無音の区間を引く。
- `project.py::_build_ffmpeg_cmd`: adelay を足す所（l.2073 付近）の直後・形式統一の分岐の前に `a_filters.extend(_build_mute_filters(self, obj))`。**adelay の後ろなので `t` がタイムライン秒**で、式に Object の開始が入らない。本レンダ・音声レグ・区間結合・linear の測定が同じ関数を通る。
- `viz.py` は解決後の区間を出す。`manifest_data.py` に単位と例。AudioEffect の件数（CLAUDE.md）を直す。

**M3（実測。refactor M4 が音声チェーンを `audiograph.py` へ移した後）**
- 音声チェーンに**系列の測定のモード**（今の `_loudness_measure_render` と同じ渡し方）: 最後の `amix` の代わりに、duck の後のラベルを `_is_bed` で2組に分け、組ごとに（2本以上なら `amix=normalize=0` →）`ebur128=metadata=1:framelog=quiet,ametadata=mode=print:key=lavfi.r128.M:file=<相対パス>`。2本とも `-map` して `-f null -`。出力先は `__cache__/work/stems_<鍵>/`。
- `loudness.py`: `_build_stem_measure_cmd`（`_build_loudness_measure_cmd` と同じ組み方）・`_ensure_stems`（JSON を読むか、測って書く）・`_read_stems`（形を検証。壊れていれば測り直す）・`_measure_source(path)`（source の音声に `loudnorm=print_format=json`。既存の `_parse_loudnorm_json` で読む）。**linear の測定パスと JSON は変えない**。
- `audit.py`: `audit_project(project, *, transparent=False, source=None)`。`levels` を当てる前に `_audit_audio_measured(project, source, findings)` を呼ぶ。しきい値は点検の `_rules(project)` の表に2つ足す。`Project.audit()` は `source` を渡すだけ。SCC は 7 のまま。

## 5. 鍵・dry_run・キャッシュ・版定数
- **dry_run**: mute は式だけ。実測は render の外で、収集経路を増やさない。
- **同一出力なら同一コマンド**: 解決後の秒が同じなら同じ式（書き方・積む順・`@` に依らない）。`end=None` の back は式に出さない。mute を使わない Project のコマンド・`render_key()`・スナップショットは変わらない。
- **生のパスを鍵に入れない**: 系列の JSON（`__cache__/artifacts/loudness/stems_<鍵>.json`。コマごとの M の列2本）の鍵は、測定コマンドの入力を `_src_signature`、`file=` の出力先を固定の印に替えたもの＋`_STEMS_VER`。しきい値は入れない。コマンドは dry_run か render の後の Project で組む（どちらでも同じ鍵）。
- **原子的**: `_atomic_write_text`。作り直しに全編の音声パスが要るので命中ガードを置き、命中したら `cache._touch_hit`（base M4。T14・T28）で mtime を更新する。作業用のファイルは読んだ後に消す。
- **版定数**: `_STEMS_VER` だけ。mute の式の形を変えるときは `from_project` の `audio_graph` を上げる。

## 6. 壊す互換
- `audit._is_backdrop`・`_sounding_intervals` は移し、別名を残さない。
- **M4**（README §7）: `normalize_audio(target=-14, *, true_peak=-1.5, limiter=True, sample_rate=48000)`。`mode`・`lra` は引数ごと消す（渡すと TypeError）。1パスの loudnorm は無音の後と声の無い区間を持ち上げ、mute と矛盾する。`from_project` の署名は今の linear と同じ文字列（`true_peak`・`limiter`・`sample_rate`・`mode='linear'` の順）にする。旧 linear の webm は命中し、旧 dynamic は外れるので `audio_graph` は上げない。
- 利用側: BGM を「1 Object + `loop(crossfade=)` + `mute`」へ載せ替えると、段の変わり目が「下げは境目に着地・上げは境目から」になる。

## 7. テストと受け入れ条件
- `tests/test_mute.py`（短い合成音の実レンダ。0.1 秒ごとの RMS）
  - `mute(10, 13, fade=2, back=1)`: 8〜10 秒が振幅の直線（±0.5 dB）、10〜13 秒は −90 dBFS 未満、14 秒で戻りきる。
  - 段の列（0 → −6 → −3 → 無音 → 0）が期待の区分線形と ±0.5 dB で、境目にこぶが無い。
  - `bgm @ 3` を `@ 7` に変えても、数値・アンカー名・Cue の書き方や積む順を変えても、aeval の式が文字列まで同じ。語りの文を変えると、Cue で書いた谷が語と同じ秒だけ動く。
  - `fade=0`: 隣り合う標本の差の最大が、mute なしの同じ音の 1.5 倍以下。
  - `loop(crossfade)`・`duck_under`・式の `avolume` との併用。区間 200 個。cold / warm の dry_run の一致。音声レグに同じ式。
  - 計画の点検が無音の間の重なりを数えない。
- `tests/test_audio_measure.py`: 差 12 dB の声と BGM で中央値 ±0.5 dB。差 4 dB で warning と 10 秒の区間。BGM 役が無ければ `bgm-under-voice` なし。LRA。壊れた JSON の測り直し。2回目としきい値の変更では系列を測らない。`levels` で下がる。`strict=True` で止まる。指摘のキーが §3 の表どおり。source なしの `p.audit()` と `render(strict=True)` が JSON の有無で変わらず、測定を起動しない。§3 の3つのエラー。
- `check_mute_*`（tests/test_errors.py）。スナップショット1件（loop(crossfade) + mute 3つ + duck_under）。
- M4: `mode=` が TypeError。dynamic のスナップショット（test57）の差分は loudnorm → 表記つきの volume と測定コマンドだけ。`test_normalize_linear.py` の dynamic の枝を直す。

## 8. 段階
| 段 | 大きさ | いつ（README §4） | 中身 |
|---|---|---|---|
| M0 | 小 | P1（base M3 の後） | duck した音の末尾が欠ける件（利用側の報告: 最大 0.74 秒）の再現テスト。相手1つでは再現しなかった。相手と入力の多い形で調べ、再現したら直す。**済み**（下の「M0 の結果」） |
| M1 | 中 | P1（base M3 の後） | `mute`（3つの形を最初から）・計画の点検・viz・manifest・README・スナップショット。**済み**（下の「M1 の結果」） |
| M3 | 中 | P4（refactor M4 の直後） | `p.audit(source=)`・系列の測定・`_audit_audio_measured`。**済み**（下の「M3 の結果」） |
| M4 | 小 | P4（M3 の後） | `normalize_audio` を測定 → 一定の増幅だけに。**済み**（下の「M4 の結果」） |

M2 は欠番（Cue の受け口は M1 に含めた）。

**M0 の結果**（再現して直した）: 原因は FFmpeg 8 の `sidechaincompress` が本線（下げる音）の EOF を受けた時点で、検出用枝のまだ届いていない分の本線を捨てて終わること。欠けるのは「相手が本線の終わりの後も鳴っている」形で（検出用枝が素材の読み込みを待つ）、本線が 48kHz の素材（途中にリサンプラが無く EOF がすぐ届く）だと出やすい。相手の本数（入力の数）が多いほど出やすいが、相手1つでも欠ける。相手が本線より先に止む形では検出用枝が apad の無音をすぐ出せるので欠けない（「相手1つでは再現しなかった」のはこの形だったため）。直しは本線を apad で延ばし、長さを本線の写し（音量 0）を先頭にした `amix(duration=first)` で決める（値は欠けなかった回とビット単位で同じ。CLAUDE.md §5）。`tests/test_duck_tail.py` の実レンダ（BGM は左だけ・声は中央、L−R の 20ms 窓で無音を探す）の結果:

| 形 | 直す前（3 回で欠けた回数・欠けの長さの例。欠けは実行ごとに不定なので回数は目安。0/3 の形（区間結合の音声レグなど）でも別の実行では欠けることがある） | 直した後（3 回） |
|---|---|---|
| 相手1つ（6 秒）が本線（5 秒、48kHz、素材の終わりで終わる）より長い。1 回の試験で 6 回レンダ | 3/3（0.82 秒など） | 欠けない |
| 相手1つ（BGM 12 秒の後まで鳴る声）。以下の形は BGM 12 秒・声は 0.5 秒から並べ最後の1本が BGM の後まで | 0/3 | 欠けない |
| 声 10 本・hold 0 / hold 600 | 0/3・0/3 | 欠けない |
| 声 10 本・BGM 44.1kHz | 0/3 | 欠けない |
| 声 40 本（BGM 24 秒）・hold 0 / hold 600 | 3/3（0.90 秒）・2/3（0.56 秒） | 欠けない |
| loop の BGM（5 秒の素材）・声 20 本・hold 600 | 0/3 | 欠けない |
| 断片に切った BGM（3 つ）・重なる声だけ相手・hold 0 / hold 600 | 3/3・3/3（0.20〜0.76 秒） | 欠けない |
| 声 20 本・`normalize_audio(mode="dynamic")` | 3/3（1.12 秒など） | 欠けない |
| 声 20 本・hold 600・`mode="linear"` | 2/3 以上（0.92 秒など） | 欠けない |
| 声 20 本・hold 600・並列レンダの音声レグ（`parallel=2`） | 1/3 以上 | 欠けない |
| 声 20 本・hold 600・linear・区間結合の音声レグ | 0/3 | 欠けない |

直した後の音声の長さはどの形も期待（最後の声の終わり）と 0.013 秒以内（AAC の端数）、最後の 1 秒の L−R の RMS は −13〜−24 dBFS（最後の声で下がっているが鳴っている）。声は TTS の代わりの 24kHz モノラルの wav（narrate は使っていない）。

**M1 の結果**（実装で決めた細部）: フィルタは §4 の volume（eval=frame）ではなく `asetpts=N/SR/TB` → `aeval='val(ch)*(式)':c=same` にした。volume は 256 サンプルに刻んでも fade=0 の 10ms のランプが2段の段差になり、§7 のクリックの条件（隣り合う標本の差が 1.5 倍以下）を満たさない（実測 6.6 倍）。aeval は標本ごとに評価するので、式はランプを含む効く範囲の端で時間を割った `if(lt(t, 境目))` の二分木にし、各小区間に効く区間の項だけの `min` を置く（区間 200 個・21 秒の書き出しが約 1.4 秒）。asetpts は、loop(crossfade=, head>0) の後の adelay が頭の無音のフレームに pts を付けず aeval の t が NaN になる件（end=None の区間で AAC が止まった）の手当て。§11 の1: `time()` なしの `loop` の Object は尺が決まらないので `.end` は解けない（`time(秒)`・`until()` で尺を決めるか、アンカー名で書く）。

**M3 の結果**（実装で決めた細部）:
- 測定のモードの渡し方（§11 の3）: `Project._stem_measure_dir`（ametadata の書き出し先のフォルダ。測っている間だけ。
  ほかは None）。`_build_ffmpeg_cmd` は linear の測定と同じ fmt（kind "measure"）・音声だけで組み、`audiograph._build_audio_graph(…, stems=)`
  が `_duck_graph` の後で `_mix_labels`・`_normalize_tail` の代わりに `_stem_taps` を置く（出力ラベルのリスト
  `[stem_bed]`・`[stem_fg]` を両方 -map。`-vn -f null -t 総尺 -`）。書き出し先は cwd からの相対で区切りは `/`。
- 鍵は書き出し先を固定の印 `<STEMS_DIR>` にして組んだコマンドから作る（`_stems_key`。実行するコマンドは作業フォルダ
  `__cache__/work/stems_<鍵>/` で組み直す）。JSON は `{"ver", "dt": 0.1, "bed", "fg"}`（M の列。コマ番号は
  pts_time / 0.1 の四捨五入、書き出されないコマは null）。
- BGM 役か前景の音声が無い Project は系列を測らない（`audio-balance` だけ。差の値は null）。
- `bgm-under-voice` の区間: 両方鳴るコマが 20 以上（両方鳴るコマの全体がそれより少なければその数）ある 10 秒の窓のうち、差の中央値が
  最小のもの（窓の頭は両方鳴るコマの秒。総尺の中へ寄せる。総尺が 10 秒以下なら [0, 総尺]）。
- `audio-balance` の `data` のキーは `integrated`・`true_peak`・`lra`・`bed_ratio`・`median`・`p10`・`p90`
  （§11 の2）。source の尺が総尺と 0.5 秒以上違えば文に書く。
- 分位は隣り合う値の線形補間。しきい値（`bgm_under_voice`・`lra_max`）は `_merge_rules` の規則（正の有限数）。
- 見本（VOICEVOX の語り3文＋合成の BGM（`loop()`・`avolume(0.12)`）、19 秒）: 系列の差の中央値 7.70 dB（P10 −0.55・P90 12.07、両方鳴るコマ 134）。声だけ・BGM だけを別々に書き出した mp4 を ebur128 の framelog で測り同じ基準で求めた値は 7.70 dB（−0.58・12.07）。duck_under（ratio=4）を足すと 9.77 dB。統合は ebur128 の Summary と同じ −27.1 LUFS。統合・LRA とも loudnorm の値なので ebur128 の Summary とは計算が違い、統合は 0.5 LU 程度まで違いうる（ほかの素材で 0.3 LU、語りと正弦波の BGM の 18 秒の見本で loudnorm −27.1・ebur128 −26.6 LUFS の 0.5 LU）。LRA はこの見本で loudnorm 3.9 LU・ebur128 5.0 LU。

**M4 の結果**（実装で決めた細部）:
- `normalize_audio(target=-14, *, true_peak=-1.5, limiter=True, sample_rate=48000)`。`mode`・`lra` は引数ごと消した
  （渡すと Python の TypeError。受けて置き換える口・案内つきのエラーは作らない）。`state._NORMALIZE_AUDIO_MODES` と
  manifest の `mode`・`lra` の項も消した。`Project._loudnorm_options` は `{true_peak, limiter, sample_rate}` の3つ。
- `audiograph._normalize_tail` は分岐なしで増幅（`volume=<増幅>dB` か dry_run の表記）→ aresample → alimiter。
  `_loudnorm_options` が無いときの既定の dict（dynamic の頃の名残）も消した。
- `loudness._linear_mode` は `_normalize_on`（正規化が設定されているか）へ改名した（segments.py の音声レグの鍵が使う）。
  音声レグの鍵・測定の鍵・測定 JSON は変えていない。
- `from_project` の署名は `dict(_loudnorm_options)` に `mode='linear'` を足した文字列（旧 linear と同じ）。
- スナップショットの差は test57（旧 dynamic）だけ: main の `[aout]loudnorm=I=-14:TP=-2.0:LRA=11[aout_ln];[aout_ln]aresample`
  が `[aout]volume=<MEASURED_GAIN>dB[aout_gain];[aout_gain]aresample` になり、cache 側に測定コマンド
  （`__cache__/artifacts/loudness/<鍵>.json`）が1つ増えた。並列レンダの控えは変わらない（normalize を使う spec が無い）。
- `tests/test_duck_tail.py` の一覧から旧 dynamic の形（`voices20_dynamic`）を外した（M0 の表の行は直す前の記録として残す）。

## 9. やらないこと・後回し・ユーザに決めてもらうこと
- **作らない**（README §10 のほか）: BGM 役を名乗るだけの API、フェードの曲線の選択、止めた曲を頭から戻す引数、時刻のタプル。
- **後回し**: 曲の途中から鳴らす `loop` の引数、短期ラウドネスの山と谷の時刻、映像の実測。`audio_sequence` に消費された後の Object へ付けた AudioEffect（mute も avolume も）は黙って効かない（前からの挙動）。拒否するか警告するかは後の段で決める。
- **決定済み**（README §7・§8.1）: dynamic の削除。しきい値は初期値（6 dB・10 LU）で入れ、後で確定する。
- **決めてもらうこと**: 利用側の BGM を新しい話から mute の形へ移すか（段の変わり目の聞こえ方が少し変わる）。

## 10. 採らなかった案と理由（短く）
- 「数値とアンカー名を先に入れ、Cue は後で」: 解決を2度作ることになる（T2）。
- 「測定が無いことを info で出す」「LRA を今の JSON から計画の点検へ」: 素の `p.audit()` が JSON の有無で変わる。
- 「M4 で `audio_graph` を上げる」: 署名を今の linear の形にすれば旧 dynamic だけ外れる。

## 11. 他の領域との取り決め（README §5 の番号）と、未解決
**取り決め**
- **T1・T2・T3・T28（土台）**: 解くのは `timeline._abs_seconds(project, value)`、検証は `_require_when`（カメラと共用。旧未解決1）。viz の表示に Cue のアドレスは出さない。別レイヤーの語は `anchor(名前, at=Cue)` と `cue(名前)`、場面・名札は `名前.start`・`名前.end`。
- **T14・T15（点検）**: JSON の命中は `cache._touch_hit`。指摘の形と `levels` は点検 M1 のもの。`p.audit(source=)` の入口は音の M3 が作る。
- **整地**: 音声グラフの移動は refactor M4（音の M3 の直前）。M1 が足す1行は文字列を変えずに移る。
- **T22（レビュー・点検）**: 音のコメントの候補は、移した先の `filters/audio.py::_sounding_intervals` を呼ぶ。

**実装のときに決める**
1. 尺を書かない `loop` の Object の `.end` が総尺の終わりへ解けるか。解けなければ「`loop` の出」は名前つきのアンカーで書く。
2. `data` の中のキー名は点検 M1 が決める（音は §3 の表のキーを `data` に入れる）。音の M3 が `configure(audit=)` のキーに `bgm_under_voice`（6）・`lra_max`（10）を足す。
3. `audiograph.py` の関数名と、測定のモードの渡し方。→ M3 で `_stem_taps` と `Project._stem_measure_dir` にした（§8 の「M3 の結果」）。
