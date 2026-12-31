# Yerel API sözleşmesi (protokol 1)

- Yalnız `127.0.0.1`. `/v1/health` dışındaki her `/v1` isteği `X-Wavedotz-Token` başlığı ister. Panel anahtarı `/#t=<anahtar>` parçasından okur.
- Hata gövdesi: `{"error": {"code": "stale_revision", "message": "Türkçe açıklama"}}`. Kodlar: 401, 403, 404, 409, 422, 503.
- Panel `health.protocol` değerini kendi sürümüyle karşılaştırır.
- Tipler: `backend/wavedotz/core/contracts.py`, `backend/wavedotz/core/config.py`.

| Method/path | İstek | Yanıt |
|---|---|---|
| GET /v1/health | | `{app:"wavedotz", version, protocol:1, bridge:{name, connected}}` |
| GET /v1/status | | `{bridge:{name,connected}, providers:[{id,label,installed,signed_in}], project:Project\|null, active_run:Run\|null}` |
| GET /v1/capabilities | | `{adapter, capabilities:{ad:{support,evidence,fallback}}, autonomous_allowed}` |
| POST /v1/projects/sync | `{}` | Açık DAW projesini okur, gerekirse yeni revizyon açar: `Project` |
| GET /v1/projects | | `[Project]` |
| GET /v1/projects/{id}/snapshot | | `{revision:Revision, snapshot:Snapshot}` |
| GET /v1/projects/{id}/revisions | | `[Revision]`, yeniden eskiye |
| POST /v1/runs | `RunRequest` | `Run` (202) |
| GET /v1/runs?project_id= | | `[Run]`, yeniden eskiye, en çok 50 |
| GET /v1/runs/{id} | | `Run` |
| GET /v1/runs/{id}/events?after=SEQ | | SSE. `id:` seq, `data:` Event JSON. Kaldığı yerden tekrar oynatır, run bitince `event: end` yollayıp kapanır |
| POST /v1/runs/{id}/approve | `{plan_id, revision, decision:"approve"\|"reject"}` | `Run` |
| POST /v1/runs/{id}/cancel | `{}` | `Run` |
| POST /v1/revisions/{id}/restore | `{confirm:true}` | `Project` |
| POST /v1/revisions/{id}/render | `{}` | `Artifact` (analysis dahil) |
| POST /v1/revisions/{id}/audio | `{path}` | FL'den dışa aktarılan WAV'ı revizyona ekler (izinli klasörden): `Artifact` |
| GET /v1/mastering/profiles | | `[DeliveryProfile]` |
| POST /v1/artifacts/{id}/master | `DeliveryProfile` | Yeni master dosyası: `Artifact`; sonuç `analysis.metrics.delivery` |
| POST /v1/import/scan | `{roots:[yol]}` | İzinli klasörlerde FLP/WAV/MIDI envanteri |
| POST /v1/import/card | `CardIn` (`services.py`): `{path, genre:[], status:"draft"\|"approved", rights:"unknown"\|"user_authorized", bpm, key, brief, comment, decisions, counterexamples}` | `{note, conflict}`; izinli klasördeki FLP/WAV/MIDI için referans notu |
| POST /v1/projects/{id}/delete | `{confirm}` | `confirm:false` yalnız etkiyi döner, `true` siler: `{deleted, revisions, runs, files, bytes, feedback, preferences_affected, notes_kept}`; `notes_kept`: elle düzenlendiği için bırakılan notlar. Kullanıcının .flp dosyasına dokunmaz |
| POST /v1/backup | `{}` | `{path}`; veritabanı, ayar ve notlar (.zip). Geri yükleme: `wavedotz --restore <zip>` |
| GET /v1/artifacts?project_id= | | `[Artifact]` |
| GET /v1/artifacts/{id}/audio | | WAV. `<audio>` başlık gönderemediği için panel fetch + blob URL kullanır |
| POST /v1/ab | `{a_artifact_id, b_artifact_id}` | `{a_gain_db, b_gain_db, target_lufs}`; seviye eşitleme için |
| POST /v1/feedback | `FeedbackIn` | `{id, candidate:Preference\|null, saved:str\|null}`; `approve` açık projeyi kaydeder, `saved` sonucun metnidir |
| GET /v1/memory/search?q=&genre= | | `[MemoryHit]` |
| GET /v1/memory/preferences | | `[Preference]` |
| POST /v1/memory/preferences/{id}/review | `{decision:"confirm"\|"reject"\|"deprecate"}` | `Preference` |
| GET /v1/config | | `Config`; `ETag` başlığı ayar sürümüdür |
| PUT /v1/config | `Config`; isteğe bağlı `If-Match` | `Config`; sürüm eskiyse 409 `config_changed` |
| GET /v1/update | | `{current, latest, available, checked_at, unsupported, result:{ok,tag,message,at}\|null}`; `unsupported` doluysa neden kurulamadığı |
| POST /v1/update/check | `{}` | GitHub etiketlerini şimdi sorar, aynı yanıt |
| POST /v1/update/install | `{confirm:true}` | `{installing, backup}` (202). Servis kapanır, güncellenir, panel yeni sekmede açılır |
| GET /v1/library | | `{projects:{scanning,message}, sample_root, default_root, exists, scanning, count, truncated, types:{tür:adet}, type_labels:{tür:ad}, plugins, external_plugins, role_labels:{işlev:ad}}`; `sample_root` etkin klasör |
| POST /v1/library/scan | `{}` | Klasörü ve plugin kayıtlarını yeniden okur, aynı yanıt (202). `scanning` bitene kadar yokla |
| GET /v1/library/samples?q=&type=&limit= | | `[{id, name, folder, type, bpm, playable}]`; `playable:false` tarayıcıda çalmaz |
| GET /v1/library/samples/{id}/audio | | Ses dosyası (fetch + blob) |
| GET /v1/library/plugins | | `[{name, kind:"effect"\|"generator", external, vendor, role, source:"user"\|"name"\|"fl"\|"unknown"}]` |
| POST /v1/runs/{id}/kit | `{}` | `plan.proposal.samples` doluysa seslerin kopyasını tek klasöre koyar ve klasörü açar: `{path, files:[ad]}` |
| POST /v1/providers/{id}/login | `{}` | `{ok:true}`; CLI'ın kendi giriş penceresi |
| GET /v1/usage | | `[{provider, model, calls, input_tokens, output_tokens, seconds}]` |

```
Project  = {id, title, active_revision, active_revision_id, status}
Revision = {id, project_id, number, parent_id, reason, created_at, snapshot_hash, restorable}
Run      = {id, project_id, prompt, mode, status, base_revision, summary, error, plan:Plan|null, start_at, end_at,
            budget:{max_calls,max_revisions,max_seconds}, calls_used,
            result_revision_id|null}
Plan     = {id, run_id, base_revision, risk, needs_approval, proposal:Proposal, diff:[{op, target, before, after}]}
Proposal = {summary, verdict:"liked"|"disliked"|"undo"|null, listen:{start_bar, seconds, pattern:int|null}|null, audition:[id], operations, samples:[{id, use, name}], evidence, uncertainties, verification_plan}
Artifact  = {id, project_id, revision_id, kind, created_at, status, analysis:{metrics}|null}
Config.privacy = {consents:{agy|codex|claude: bool}, cloud_audio:bool, error_reports:bool, allowed_asset_roots:[path]}
Config.ui = {producer_name:str, theme:"mor"|"mavi"|"kirmizi"|"yesil"|"sari"|"kontrast", open_with_fl:bool}
```

`Config.privacy.consents`: izin yazılı olmayan ya da `false` olan sağlayıcı çağrılmaz; hiç izin yoksa `POST /v1/runs` 403 döner ve panel ilk açılışta sorar.

`Config.ui`: `producer_name` (en çok 60 karakter; boşsa panel ilk açılışta sorar, değişince `00-Identity/Produktor.md` güncellenir), `theme` (varsayılan `"mor"`), `open_with_fl` (varsayılan `true`; FL Studio açılınca sohbet balonunun gelmesi).

Config.library.projects_root isteğe bağlı, var olan bir klasörün tam yoludur. Varsayılan `null` taramayı kapatır. Klasör kaydında ve açılışta `memory.vault_write` açıksa arka planda taranır. `GET /v1/library` yanıtında `projects.scanning` ve `projects.message` proje taramasına aittir.

`POST /v1/runs` üzerinden model çağrısı harcamayan komutlar

- `projelerimi tara` taramayı başlatır veya süren taramanın durumunu verir.
- `feedback: …` ve `geri bildirim: …` yorumu aday tercih olarak saklar. Revizyon gerekmez.
- `değerlendir` ve `feedback` son planlı çalışmayı hatırlatıp yorum ister.

Açık proje bilgisi yoksa bu komutlar yerel Hafıza projesine kaydedilir. Obsidian yazımı açıksa çalışmaların sonucu `09-Evaluations/YYYY-AA-GG.md` dosyasına eklenir. Sadece soru ve yanıt içeren çalışmalar atlanır. Model belleğine en fazla bir günlük ve etkin projelerin okunabilir `05-Projects/Aliskanliklar.md` özeti girer.

Run durumları: `queued, running, awaiting_approval, awaiting_human, done, failed, cancelled`.

Olay tipleri: `run.started, task.started, task.completed, plan.ready, approval.requested, approval.resolved,
checkpoint.created, operation.applied, operation.failed, verify.completed, render.ready, analysis.ready,
restore.completed, project.saved, project.undone, file.ready, audio.capture, audio.heard, beat.heard, playback.waiting, memory.learned, diagnosis.ready, manual_change.detected, budget.limit, run.completed, run.failed, run.cancelled`.
`operation.applied`: `op, target, before, after`. `operation.failed`: `op, target, message`. `plan.ready`: `plan_id, risk`.
Ölçüm sorunları `analysis.metrics.problems` içindedir.
`file.ready`: diziliş (`arrange_patterns`) başlıyor; proje yedeklenip kaydedildi, dosyası değiştiriliyor ve FL projeyi yeniden yüklüyor. Sonuç geri okunur, yeni revizyon açılır. `arrange_patterns.keep=true` mevcut klipleri korur, yalnız ekler.
`audio.capture`: model şarkıyı duymak istedi (`Proposal.listen`); kayıt, ölçüm ve izin varsa dinleme aynı çalışmada, en çok bir kez yapılır. Kayıtta `metrics.kayıt` ve `metrics.dinleme` bulunur, seviye eşitlidir.
`playback.waiting`: plan kanal ekliyor ama FL çalıyor (haber verilip durdurulur) ya da bir menüsü açık; engel kalkınca kendiliğinden uygulanır (en çok 10 dk beklenir).
`audio.heard` ve `beat.heard` olaylarının `comment` alanı dinleme yorumudur. `project.undone` geri alma sonucunu bildirir.
`beat.heard.takes`: dinletilen kayıtlar, `{new:{id,peaks}, old?:{id,peaks}}`; `id` ile `/v1/artifacts/{id}/audio` çalınır. Projede son 20 kayıt tutulur, eskisi 404 döner; kayıt saklanamadıysa boştur.
`beat.heard`: sesi etkileyen değişikliğin eski ve yeni hâli karşılaştırmalı dinletildi (`ok`); uymuyorsa aynı çalışmada en çok 2 kez düzeltilir, karar zevke bağlıysa ya da hâlâ uymuyorsa kullanıcıya sorulur. Yazılan pattern ya da modelin o çalışmada dinlediği yer kullanılır; ikisi de yoksa dinletilmez. Copilot modunda düzeltme yalnız o çalışmanın yazdığı yerlere dokunuyorsa yeniden onay sorulmaz. Dinleyebilen izinli model yoksa sıradaki model yerel ölçümden karar verir (`task.*` rolü yine `listener`); `rhythm` rolü notaları aynı anda denetler.
`diagnosis.ready`: hatanın nedeni ve çözümü, bitiş olayından hemen önce. `solved`: önceki sorun giderildi. `url` varsa GitHub kaydı ya da doldurulmuş `issues/new` bağlantısıdır.
`needs_approval`: `collaborative` modda FL bağlantısı geri almayı destekliyorsa R2 için `false`; `copilot` modunda R2 ve üstü `true`.
`audition`: model, eklemeden önce kütüphaneden en çok 12 sesi duymak istedi. İzin varsa adsız kopyaları dinleyiciye gider (çalışma başına bir kez), yorumlar veri klasöründeki `sounds.json` içinde kalır; aynı ses yeniden gönderilmez.
`data.message` varsa kullanıcıya gösterilecek kısa Türkçe metindir. `task.*` olaylarında `data.role`, `data.provider`.
