# -*- coding: utf-8 -*-
"""名札の行（base M2）: Object ごとの ID・自動の葉・内容の署名・場面・作った行・info・部品。

project を第1引数に取る自由関数だけを置く（parallel.py・segments.py と同じ型。project.py は
import しない）。import は cache・context・expr・objects・timeline への一方向で、ここを import
するのは SCC の外のモジュール（layercache.py・audit.py・時刻表）だけなので、SCC（7）は増えない。

rows(project) は、タイムラインを解いた Project（render() / dry_run の後）の Object ごとに
1行の dict を、作った順（Project へ登録した連番 _serial）に返す:

  id        名札の ID（文脈/葉）。名札が無ければ自動の「文脈/種類#n」
  auto      自動の ID なら True（手掛かりで、正ではない。照合は「明示の ID → 文脈＋種類＋sig
            → 時刻」の順。文脈は id の最後の / より前）
  sig       内容の署名（_sig_key([種類, 素材の署名, op の署名…])。素材は _src_signature、text 系は
            合成 source。op は鍵と同じ _op_fingerprint_str で書き、params の中の Object（duck_under の
            相手）・入れ子の Expr・既定の repr（アドレス入り）の値だけを「種類:素材の署名」・
            to_ffmpeg('u') などの組むたびに変わらない書き方に替える（_op_sig）。焼く前の値
            （_audio_source・_pre_checkpoint_ops・web の _web_source）で作るので、チェックポイント・
            web の差し替えの前後・dry_run を何度組んでも・プロジェクトの置き場所を変えても同じ）
  scene     一番内側の場面の ID（文脈のその場面までの段。場面の外は None）
  site      作った行（「パス:行」。レイヤーのフォルダからの相対、外なら basename）
  info      名札の info（外の文脈から継ぎ、内側が勝つ）
  kind      種類（図は framekit の kind、ほかは作ったときの media_type）
  start     開始秒（解いた start_time）
  duration  表示の尺（秒）。レンダが使う値（Project._resolve_obj_duration。enable の窓と同じ）で、
            time() の無い動画・音声は素材の長さ、time() の無い静止画・字は既定の 5 秒。
            決まらなければ None
  parts     obj.part() の表（{id, name, rect, at, until, text, size, spoken, skim, info}。
            id は「行の id:name」）

自動の葉の n は、同じ文脈・種類の Object を作った順に 1 から振る。名札を付けた Object も番号を
1つ使う（その番号を名乗らないだけ）ので、名札を付け足しても、ほかの Object の自動の ID は変わらない。
別の場面・別の種類の Object を足しても変わらない（同じ文脈・種類の前に足すと後ろがずれる）。
自動の ID が明示の名札と同じ ID になるときだけ、その文脈・種類の Object の数より後ろの番号を使う
（行の ID は重ならない）。
キャッシュから再生したレイヤーは、作ったときにメタへ控えた行（layer_rows。layercache.py が
anchors.json に書く）から出し、n は同じ規則で数え直す（同じ内容なら、レイヤーを実行したときと
同じ行になる）。控えの無い古いメタ（base M2 より前）のレイヤーは行を出さない（そのレイヤーの
Object は数に入らないので、同じ文脈・種類で後ろの Object の自動の ID がずれる。cache='make' で
作り直すと戻る）。

object_rows(project) は行と Object の組（rows と同じ順。時刻表・点検が行から Object へ戻る）、
object_ids(project) は Object → 行の ID（p.audit() の指摘の ref）、
cues(project) は語の Cue（say.at("語")）の記録（p.audit() の cue-approx・時刻表の cues）。
名札・info・site・部品はどの鍵にも入らない（ここは読むだけで、何も生成しない）。
"""
import json
import types

from scriptvedit.cache import _op_fingerprint_str, _sig_key, _src_signature
from scriptvedit.context import activate, current_project
from scriptvedit.expr import Expr
from scriptvedit.objects import Object
from scriptvedit.timeline import _abs_seconds, _scene_id, _scope_path

# メタに控える生の行（layer_rows）のキー。id は明示の名札の ID か None（自動の葉は rows が
# 数える）、ctx は文脈の段を / でつないだもの（文脈の外は ""）
_RAW_KEYS = ("id", "ctx", "kind", "sig", "scene", "site", "info", "start", "duration", "parts")

# メタに控える語の Cue の記録（layer_cues）のキー
_CUE_KEYS = ("word", "nth", "precision", "text", "t", "owner")

# repr がアドレス入りになる型（関数・メソッド）。__repr__ を持たない型も同じ扱い（_address_repr）
_FUNCTION_TYPES = (types.FunctionType, types.MethodType, types.BuiltinFunctionType)


def _jsonable(value):
    """JSON に通した写し（tuple は list に。生きた Object の行と、メタから再生した行を同じ形にする）"""
    return json.loads(json.dumps(value, ensure_ascii=False))


def _row_kind(obj):
    """自動の葉の種類（図は framekit の kind、ほかは作ったときの media_type）"""
    return obj._kind or obj.media_type


def _origin_source(obj):
    """署名に使う素材（web・チェックポイントで source が差し替わる前のもの）"""
    if obj._web_source:
        return obj._web_source
    return obj._audio_source or obj.source


def _content_src(obj):
    """署名に使う素材の書き方（text 系は合成 source、ほかは焼く前の素材の _src_signature）"""
    if obj.media_type == "text":
        return str(obj.source)   # 合成 source（文字と書式から決まる text://…）
    return _src_signature(_origin_source(obj))


# --- op の署名（組むたび・置き場所で変わらない書き方） -------------------------
#
# 鍵の _op_fingerprint_str は params の値を repr で書く（Expr だけは to_ffmpeg）。焼ける op の
# 値（数・文字列・色）はそれで安定するが、音声の op には Object を持つもの（duck_under の
# other）があり、Object.__repr__ は素材の絶対パスと op の params（Expr はアドレス）を含む。
# 鍵の関数は変えず（鍵は出力に効く）、その値だけを安定な書き方に替えた見かけの op を渡す。

class _Shown:
    """repr が渡した文字列になる値（_op_fingerprint_str へ安定な書き方を渡す）"""
    __slots__ = ("text",)

    def __init__(self, text):
        self.text = text

    def __repr__(self):
        return self.text


class _OpView:
    """params だけを差し替えた op の見かけ（ほかの属性は元の op を読む）"""

    def __init__(self, op, params):
        self._op = op
        self.params = params

    def __getattr__(self, name):
        return getattr(self._op, name)


def _address_repr(value):
    """repr がアドレス入りの既定のものか（関数・メソッドと、__repr__ を持たない型）"""
    return isinstance(value, _FUNCTION_TYPES) or type(value).__repr__ is object.__repr__


def _unstable(value, nested=False):
    """repr が組むたび・置き場所で変わりうる値を含むか（Object・入れ子の Expr・アドレス入りの repr）"""
    if isinstance(value, Expr):
        return nested   # 一番上の段の Expr は _op_fingerprint_str が to_ffmpeg('u') で書く
    if isinstance(value, Object):
        return True
    if isinstance(value, (list, tuple)):
        return any(_unstable(v, True) for v in value)
    if isinstance(value, dict):
        return any(_unstable(k, True) or _unstable(v, True) for k, v in value.items())
    return _address_repr(value)


def _stable_text(value):
    """値の安定な書き方（Expr は to_ffmpeg('u')、Object は「種類:素材の署名」、入れ物は中を同じ規則で）"""
    if isinstance(value, Expr):
        return value.to_ffmpeg("u")
    if isinstance(value, Object):
        return f"Object({_row_kind(value)}:{_content_src(value)})"
    if isinstance(value, tuple):
        inner = ", ".join(_stable_text(v) for v in value)
        return f"({inner},)" if len(value) == 1 else f"({inner})"
    if isinstance(value, list):
        return "[" + ", ".join(_stable_text(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_stable_text(k)}: {_stable_text(v)}"
                               for k, v in value.items()) + "}"
    if _address_repr(value):
        return f"<{getattr(value, '__qualname__', None) or type(value).__qualname__}>"
    return repr(value)


def _op_sig(op):
    """op の署名（鍵と同じ _op_fingerprint_str。変わりうる値だけ安定な書き方に替えて渡す）"""
    params = op.params
    if not any(_unstable(v) for v in params.values()):
        return _op_fingerprint_str(op)
    shown = {k: (_Shown(_stable_text(v)) if _unstable(v) else v) for k, v in params.items()}
    return _op_fingerprint_str(_OpView(op, shown))


def _row_sig(obj, kind):
    """内容の署名（16 桁）。名札・info・site・部品・文脈は入れない"""
    pre = obj._pre_checkpoint_ops
    transforms, effects = pre if pre is not None else (obj.transforms, obj.effects)
    sigs = [kind, _content_src(obj)]
    sigs.extend(f"t:{_op_sig(op)}" for op in transforms)
    sigs.extend(f"e:{_op_sig(op)}" for op in effects)
    sigs.extend(f"a:{_op_sig(op)}" for op in obj.audio_effects)
    return _sig_key(sigs)


def _shown_duration(project, obj):
    """表示の尺（Project._resolve_obj_duration。レンダが enable の窓に使う値）。決まらなければ None。

    length()（time() の無い動画・音声）は現在の Project で probe するので、その間だけ project を
    現在の Project にする（render() の後に別の Project を作ってから呼んでも同じ値）。
    """
    prev = current_project()
    if prev is not project:
        activate(project)
    try:
        return project._resolve_obj_duration(obj)
    except RuntimeError:   # 実レンダの後で素材の尺が取れない（レンダ自身も止まる）
        return None
    finally:
        if prev is not project:
            activate(prev)


def _raw_row(project, obj):
    """Object 1つの生の行（自動の葉はまだ数えない。layer_rows・rows の材料）"""
    kind = _row_kind(obj)
    return _jsonable({
        "id": obj._tag,
        "ctx": _scope_path(obj._scope),
        "kind": kind,
        "sig": _row_sig(obj, kind),
        "scene": _scene_id(obj._scope),
        "site": obj._site,
        "info": obj._info,
        "start": obj.start_time,
        "duration": _shown_duration(project, obj),
        "parts": obj._parts,
    })


def _auto_id(ctx, kind, n):
    """自動の ID（「文脈/種類#n」。文脈の外は「種類#n」）"""
    leaf = f"{kind}#{n}"
    return f"{ctx}/{leaf}" if ctx else leaf


def _number(keys):
    """行の (明示の名札の ID か None, 文脈, 種類) の列から、行の ID を同じ順に返す。

    自動の ID は「文脈/種類#n」。n は同じ文脈・種類の行の作った順（1 から）で、明示の名札の行も
    番号を1つ使う（名乗らないだけ）。自動の ID が明示の名札の ID と同じになるときは、その文脈・
    種類の行の数より後ろの番号を使う（位置で決まる番号とも、明示の名札とも重ならない）。
    """
    explicit = {tid for tid, _ctx, _kind in keys if tid is not None}
    totals = {}
    for _tid, ctx, kind in keys:
        totals[(ctx, kind)] = totals.get((ctx, kind), 0) + 1
    seen, spill, ids = {}, {}, []
    for tid, ctx, kind in keys:
        key = (ctx, kind)
        n = seen[key] = seen.get(key, 0) + 1
        if tid is None:
            tid = _auto_id(ctx, kind, n)
            while tid in explicit:
                m = spill[key] = spill.get(key, totals[key]) + 1
                tid = _auto_id(ctx, kind, m)
        ids.append(tid)
    return ids


def _finish_row(raw, tid):
    """生の行に ID と auto を付け、部品に ID（「行の ID:部品名」）を付ける"""
    parts = [dict({"id": f"{tid}:{p['name']}"}, **p) for p in raw["parts"]]
    return {"id": tid, "auto": raw.get("id") is None, "sig": raw["sig"], "scene": raw["scene"],
            "site": raw["site"], "info": raw["info"], "kind": raw["kind"],
            "start": raw["start"], "duration": raw["duration"], "parts": parts}


def _entries(project):
    """(Object か None, 再生の Object か None, 控えの生の行か None) を作った順に並べた列と、行の ID。

    実行したレイヤーの Object は生の行をまだ作らない（署名・尺は object_rows だけが求める。
    cues は ID だけを使う）。キャッシュから再生したレイヤーは、メタに控えた行をその再生の
    Object の位置（登録の連番）に並べる。
    """
    replay = getattr(project, "_layer_cache_rows", None) or {}
    units = []
    for index, obj in enumerate(project.objects):
        if not isinstance(obj, Object):
            continue
        serial = obj._serial
        key = (serial is None, serial if serial is not None else 0, index)
        stored = replay.get(id(obj))
        if stored is not None:
            units.append((key, [(None, obj, raw) for raw in _jsonable(stored)]))
        else:
            units.append((key, [(obj, None, None)]))
    units.sort(key=lambda u: u[0])
    entries = [entry for _key, group in units for entry in group]
    keys = [(raw.get("id"), raw["ctx"], raw["kind"]) if raw is not None
            else (obj._tag, _scope_path(obj._scope), _row_kind(obj))
            for obj, _rep, raw in entries]
    return entries, _number(keys)


def object_rows(project):
    """名札の行と、その行の Object の組の列（rows と同じ順）。

    (obj, replay, row): obj は行の Object（キャッシュから再生したレイヤーの行は None）、replay は
    その行を控えから出した再生の Object（レイヤーキャッシュの動画。実行したレイヤーの行は None）、
    row は rows の行。時刻表・点検が行から Object（重ねる順・配置）へ戻るのに使う
    （自動の ID を自前で数え直さない）。
    """
    entries, ids = _entries(project)
    return [(obj, rep, _finish_row(raw if raw is not None else _raw_row(project, obj), tid))
            for (obj, rep, raw), tid in zip(entries, ids)]


def object_ids(project):
    """実行したレイヤーの Object の id → 行の ID（rows と同じ数え方。署名・尺は求めない）。

    p.audit() が指摘の ref に使う（自動の ID を自前で数え直さない）。キャッシュから再生した
    レイヤーの Object（1つの動画に行が複数ある）は入れない。
    """
    entries, ids = _entries(project)
    return {id(obj): tid for (obj, _rep, _raw), tid in zip(entries, ids) if obj is not None}


def rows(project):
    """名札の行（Object ごとに1行の dict。作った順）を返す。形はこのモジュールの docstring。

    タイムラインを解いた後（render() / dry_run の後）に呼ぶ（開始秒・尺は解いた値）。
    キャッシュから再生したレイヤーは、メタに控えた行を、その再生の Object の位置に出す。
    """
    return [row for _obj, _rep, row in object_rows(project)]


def _word_cue_records(project, word_cues):
    """語の Cue の列を記録（{word, nth, precision, text, t, owner}。owner は持ち主の Object）にする。

    同じ持ち主の同じ語（nth も同じ）は1件にまとめる。t は解いた絶対秒（時間を変える op など
    解けない語は None）。
    """
    out, seen = [], set()
    for c in word_cues:
        word, nth, precision, text = c._word
        key = (id(c._owner), word, nth)
        if key in seen:
            continue
        seen.add(key)
        try:
            t = _abs_seconds(project, c)
        except Exception:   # 解けない語（時間を変える op など）は秒なしで控える
            t = None
        out.append({"word": word, "nth": nth, "precision": precision, "text": text,
                    "t": t, "owner": c._owner})
    return out


def cues(project):
    """語の Cue（say.at("語")）の記録の列: {ref, word, nth, precision, text, t}。

    実行したレイヤーの語（Project._word_cues）と、キャッシュから再生したレイヤーの語（cache='make'
    のメタに控えた記録。Project._layer_cache_cues）を、この順に返す。同じ持ち主の同じ語（nth も
    同じ）は1件。ref は持ち主（say.audio）の行の ID（行が無い持ち主は名札の ID、どちらも無ければ
    None）、t は解いた絶対秒（解けなければ None。再生の語は作ったときに解いた秒）。
    p.audit() の cue-approx と時刻表の cues が読む。
    """
    entries, ids = _entries(project)   # ID だけ引く（署名・尺は求めない）
    live_ids, replay_ids = {}, {}
    for (obj, rep, _raw), tid in zip(entries, ids):
        if obj is not None:
            live_ids[id(obj)] = tid
        else:
            replay_ids.setdefault(id(rep), []).append(tid)
    out = []
    for rec in _word_cue_records(project, getattr(project, "_word_cues", None) or ()):
        owner = rec.pop("owner")
        rec["ref"] = live_ids.get(id(owner)) or getattr(owner, "_tag", None)
        out.append(rec)
    for rep_id, recs in (getattr(project, "_layer_cache_cues", None) or {}).items():
        ids = replay_ids.get(rep_id, [])
        for rec in recs:
            owner = rec["owner"]
            ref = (ids[owner] if isinstance(owner, int) and not isinstance(owner, bool)
                   and 0 <= owner < len(ids) else None)
            out.append({"word": rec["word"], "nth": rec["nth"], "precision": rec["precision"],
                        "text": rec["text"], "t": rec["t"], "ref": ref})
    return [{k: rec[k] for k in ("ref", "word", "nth", "precision", "text", "t")} for rec in out]


def _layer_objects(project, spec_index):
    """レイヤー1つの Object（作った順）"""
    if spec_index >= len(project._layers):
        return []
    start, end, _ = project._layers[spec_index]
    objs = [o for o in project.objects[start:end] if isinstance(o, Object)]
    return sorted(objs, key=lambda o: (o._serial is None, o._serial or 0))


def layer_rows(project, spec_index):
    """レイヤー1つの名札の生の行（cache='make' のメタに控える形。作った順・開始秒と尺つき）"""
    return [_raw_row(project, o) for o in _layer_objects(project, spec_index)]


def layer_cues(project, spec_index):
    """レイヤー1つの語の Cue（say.at("語")）の記録（cache='make' のメタに控える形）。

    {word, nth, precision, text, t, owner}。t は解いた絶対秒（解けなければ None）、owner は
    持ち主（say.audio）の layer_rows の行の添字（タイムラインに無い持ち主は None）。
    同じ持ち主の同じ語（nth も同じ）は1件にまとめる（cues と同じ）。
    """
    filename = project._layer_specs[spec_index]["filename"]
    index = {id(o): i for i, o in enumerate(_layer_objects(project, spec_index))}
    records = _word_cue_records(
        project, (getattr(project, "_layer_word_cues", None) or {}).get(filename, ()))
    for rec in records:
        rec["owner"] = index.get(id(rec["owner"]))
    return _jsonable(records)


def _meta_rows(value):
    """メタに控えた行（形が正しければそのまま、1行でも壊れていれば空）。

    1行だけ落とすと、語の記録の持ち主の添字（owner）が別の行を指すので、全部を出さない
    （壊れた控えで rows を落とさない。控えはどの鍵にも効かない）。
    """
    if not isinstance(value, list):
        return []
    for r in value:
        if not (isinstance(r, dict) and all(k in r for k in _RAW_KEYS)
                and isinstance(r["ctx"], str) and isinstance(r["kind"], str)
                and (r["id"] is None or isinstance(r["id"], str))
                and isinstance(r["info"], dict) and isinstance(r["parts"], list)
                and all(isinstance(p, dict) and isinstance(p.get("name"), str)
                        for p in r["parts"])):
            return []
    return value


def _meta_cues(value):
    """メタに控えた語の記録（形が正しければそのまま、1件でも壊れていれば空）"""
    if not isinstance(value, list):
        return []
    for c in value:
        if not (isinstance(c, dict) and all(k in c for k in _CUE_KEYS)
                and isinstance(c["word"], str) and isinstance(c["text"], str)
                and isinstance(c["precision"], str)
                and isinstance(c["nth"], int) and not isinstance(c["nth"], bool)):
            return []
    return value
