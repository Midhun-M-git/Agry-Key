import 'package:flutter/material.dart';
import '../services/mic_turn.dart';
import '../services/tts_service.dart';

class FarmInvitation extends StatelessWidget {
  final bool ml;
  final VoidCallback onTap;
  const FarmInvitation({super.key, required this.ml, required this.onTap});
  @override
  Widget build(BuildContext context) => Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: Material(
          color: const Color(0xff103f35),
          borderRadius: BorderRadius.circular(30),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
              onTap: onTap,
              child: Padding(
                  padding: const EdgeInsets.all(18),
                  child: Row(children: [
                    const CircleAvatar(
                        radius: 32,
                        backgroundColor: Color(0xffd4f793),
                        child: Icon(Icons.graphic_eq_rounded,
                            size: 38, color: Color(0xff103f35))),
                    const SizedBox(width: 16),
                    Expanded(
                        child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                          Text(ml ? 'നമുക്ക് സംസാരിക്കാം' : 'Let’s talk',
                              style: const TextStyle(
                                  color: Colors.white,
                                  fontSize: 21,
                                  fontWeight: FontWeight.bold)),
                          Text(
                              ml
                                  ? 'ഇന്ന് പറമ്പിൽ എന്തൊക്കെയുണ്ട്?'
                                  : 'What’s happening on your farm?',
                              style: const TextStyle(
                                  color: Color(0xffc9ebda), fontSize: 15)),
                        ])),
                    const Icon(Icons.mic_rounded, color: Colors.white, size: 28)
                  ])))));
}

enum VoicePhase { listening, thinking, speaking, paused, connecting }

class FarmVoice extends StatelessWidget {
  final bool ml;
  final VoicePhase phase;
  final String caption, place;
  final VoidCallback toggle, close, chat;
  final VoidCallback? replay, settings, retry, tools, online, live;
  final bool interruptible;
  final bool offline;
  final VoidCallback? changeMode;
  final ValueChanged<bool>? answer;
  final ValueChanged<String>? quickQuestion;
  final VoidCallback? budget;
  final bool entering;
  const FarmVoice(
      {super.key,
      required this.ml,
      required this.phase,
      required this.caption,
      required this.place,
      required this.toggle,
      required this.close,
      required this.chat,
      this.tools,
      this.budget,
      this.entering = false,
      this.online,
      this.live,
      this.interruptible = false,
      this.changeMode,
      this.offline = false,
      this.answer,
      this.quickQuestion,
      this.settings,
      this.retry,
      this.replay});
  @override
  Widget build(BuildContext context) {
    final listening = phase == VoicePhase.listening;
    final speaking = phase == VoicePhase.speaking;
    String t(String en, String mal) => ml ? mal : en;
    final label = switch (phase) {
      VoicePhase.listening => t('I’m listening', 'ഞാൻ കേൾക്കുന്നുണ്ട്'),
      VoicePhase.speaking => interruptible
          ? t('Speak or tap to interrupt', 'ഇടയ്ക്ക് പറയാം, അല്ലെങ്കിൽ തൊടാം')
          : t('Tap to interrupt', 'ഇടയ്ക്ക് പറയാൻ തൊടൂ'),
      VoicePhase.thinking => t('One moment…', 'ഒരു നിമിഷം…'),
      VoicePhase.paused => t('Tap to talk', 'സംസാരിക്കാൻ തൊടൂ'),
      VoicePhase.connecting => t('Getting ready…', 'തയ്യാറാകുന്നു…'),
    };
    final active = phase != VoicePhase.paused;
    final action = listening || phase == VoicePhase.connecting
        ? t('Pause', 'താൽക്കാലികമായി നിർത്തൂ')
        : label;
    final size = quickQuestion == null
        ? (MediaQuery.sizeOf(context).height * 0.26).clamp(102.0, 216.0)
        : 88.0;
    return Scaffold(
        backgroundColor: const Color(0xff092922),
        body: DecoratedBox(
            decoration: const BoxDecoration(
                gradient: RadialGradient(
                    center: Alignment(0, -0.32),
                    radius: 0.92,
                    colors: [Color(0xff205c50), Color(0xff092922)])),
            child: SafeArea(
                child: IconTheme(
                    data: const IconThemeData(color: Colors.white),
                    child: Column(children: [
                      Padding(
                          padding: const EdgeInsets.symmetric(
                              horizontal: 12, vertical: 8),
                          child: Row(children: [
                            IconButton(
                                tooltip: t('Conversation', 'സംഭാഷണം'),
                                onPressed: chat,
                                icon: const Icon(
                                    Icons.chat_bubble_outline_rounded)),
                            if (live != null)
                              IconButton(
                                  tooltip: t('Interrupt by voice • headphones',
                                      'ഇടയ്ക്ക് പറയാം • ഹെഡ്ഫോൺ'),
                                  isSelected: interruptible,
                                  onPressed: live,
                                  selectedIcon: const Icon(Icons.headphones,
                                      color: Color(0xffe9ff93)),
                                  icon: const Icon(Icons.headphones_outlined)),
                            Expanded(
                                child: Text(
                                    place.isEmpty
                                        ? t('Farm companion',
                                            'കൃഷിക്കൂട്ടുകാരൻ')
                                        : place,
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    textAlign: TextAlign.center,
                                    style: const TextStyle(
                                        color: Color(0xffddf5e9),
                                        fontSize: 17))),
                            if (changeMode != null || offline)
                              IconButton(
                                key: const Key('voice-mode'),
                                onPressed: changeMode,
                                tooltip: offline
                                    ? t('Go online', 'ഓൺലൈനാകാം')
                                    : t('Use offline', 'ഓഫ്‌ലൈനിൽ ഉപയോഗിക്കാം'),
                                icon: Icon(
                                    offline
                                        ? Icons.cloud_off
                                        : Icons.cloud_outlined,
                                    color: offline
                                        ? const Color(0xffe9ff93)
                                        : Colors.white),
                              ),
                            IconButton(
                                tooltip: t('End conversation',
                                    'സംഭാഷണം അവസാനിപ്പിക്കൂ'),
                                onPressed: close,
                                icon: const Icon(Icons.close_rounded, size: 30))
                          ])),
                      Padding(
                        padding: const EdgeInsets.only(bottom: 4),
                        child: Container(
                          padding: const EdgeInsets.symmetric(
                              horizontal: 10, vertical: 3),
                          decoration: BoxDecoration(
                            color: Colors.white.withValues(alpha: 0.12),
                            borderRadius: BorderRadius.circular(12),
                            border: Border.all(
                                color: Colors.white.withValues(alpha: 0.25)),
                          ),
                          child: Text(
                            offline
                                ? t('Offline', 'ഓഫ്‌ലൈൻ')
                                : (ml ? 'മലയാളം · Voice' : 'English · Voice'),
                            style: const TextStyle(
                                color: Color(0xffd4f793),
                                fontSize: 12,
                                fontWeight: FontWeight.w600),
                          ),
                        ),
                      ),
                      Expanded(
                          child: LayoutBuilder(
                              builder: (context, box) => SingleChildScrollView(
                                  padding: const EdgeInsets.symmetric(
                                      horizontal: 22),
                                  child: ConstrainedBox(
                                      constraints: BoxConstraints(
                                          minHeight: box.maxHeight),
                                      child: Column(
                                          mainAxisAlignment:
                                              MainAxisAlignment.center,
                                          children: [
                                            Semantics(
                                                button: true,
                                                label: action,
                                                child: GestureDetector(
                                                    onTap: toggle,
                                                    child: TweenAnimationBuilder<
                                                            double>(
                                                        tween: Tween(
                                                            end:
                                                                active ? 1 : 0),
                                                        duration: const Duration(
                                                            milliseconds: 360),
                                                        builder: (_, value, child) => ValueListenableBuilder<double>(
                                                            valueListenable: MicTurn.level,
                                                            builder: (_, level, child) => AnimatedContainer(
                                                                duration: const Duration(milliseconds: 130),
                                                                height: size,
                                                                width: size,
                                                                decoration: BoxDecoration(shape: BoxShape.circle, gradient: RadialGradient(center: const Alignment(-.38, -.55), radius: 1.12, colors: active ? const [Color(0xfffaffc9), Color(0xffb4eb93), Color(0xff49c8ab), Color(0xff226a61)] : const [Color(0xffa1bab2), Color(0xff44766b)]), boxShadow: [
                                                                  BoxShadow(
                                                                      color: const Color(
                                                                          0x332edbb3),
                                                                      blurRadius:
                                                                          38,
                                                                      spreadRadius: 12 *
                                                                              value +
                                                                          18 *
                                                                              level),
                                                                  BoxShadow(
                                                                      color: const Color(
                                                                          0x255dd6ac),
                                                                      spreadRadius: 5 +
                                                                          size *
                                                                              .07 *
                                                                              value +
                                                                          16 *
                                                                              level)
                                                                ]),
                                                                alignment: Alignment.center,
                                                                child: phase == VoicePhase.thinking || phase == VoicePhase.connecting
                                                                    ? const CircularProgressIndicator(color: Color(0xff154c3d))
                                                                    : Icon(
                                                                        speaking
                                                                            ? Icons.graphic_eq_rounded
                                                                            : listening
                                                                                ? Icons.mic_rounded
                                                                                : Icons.mic_none_rounded,
                                                                        color: const Color(0xff144f3c),
                                                                        size: size * .34)))))),
                                            SizedBox(
                                                height: quickQuestion == null
                                                    ? 36
                                                    : 10),
                                            Text(label,
                                                textAlign: TextAlign.center,
                                                style: const TextStyle(
                                                    color: Color(0xffd4f793),
                                                    fontWeight: FontWeight.w600,
                                                    fontSize: 18)),
                                            const SizedBox(height: 16),
                                            Text(caption,
                                                key: const Key('voice-caption'),
                                                textAlign: TextAlign.center,
                                                style: const TextStyle(
                                                    color: Colors.white,
                                                    fontSize: 21,
                                                    height: 1.5)),
                                            if (quickQuestion != null)
                                              const SizedBox(height: 12),
                                            if (quickQuestion != null)
                                              Wrap(
                                                  alignment:
                                                      WrapAlignment.center,
                                                  spacing: 8,
                                                  runSpacing: 6,
                                                  children: [
                                                    for (final item in [
                                                      (
                                                        Icons.grass,
                                                        t('My farm',
                                                            'എന്റെ കൃഷി'),
                                                        t('What should I do',
                                                            'എന്ത് ചെയ്യണം')
                                                      ),
                                                      (
                                                        Icons.currency_rupee,
                                                        t('Profit', 'ലാഭം'),
                                                        t('How much profit',
                                                            'ലാഭം എത്ര')
                                                      ),
                                                      (
                                                        Icons.umbrella,
                                                        t('Rain', 'മഴ'),
                                                        t('Will it rain',
                                                            'മഴ പെയ്യുമോ')
                                                      ),
                                                      (
                                                        Icons.storefront,
                                                        t('Price', 'വില'),
                                                        t('Price today',
                                                            'ഇന്നത്തെ വില')
                                                      ),
                                                      (
                                                        Icons.balance,
                                                        t('Buyers',
                                                            'വാങ്ങുന്നവർ'),
                                                        t('Compare offers',
                                                            'വില താരതമ്യം ചെയ്യൂ')
                                                      ),
                                                    ])
                                                      OutlinedButton.icon(
                                                          style: OutlinedButton.styleFrom(
                                                              foregroundColor:
                                                                  Colors.white,
                                                              minimumSize:
                                                                  const Size(
                                                                      48, 52),
                                                              side: const BorderSide(
                                                                  color: Colors
                                                                      .white54)),
                                                          onPressed: () =>
                                                              quickQuestion!(
                                                                  item.$3),
                                                          onLongPress: () =>
                                                              TTSService.speak(
                                                                  item.$3,
                                                                  language: ml
                                                                      ? 'ml'
                                                                      : 'en'),
                                                          icon: Icon(item.$1, color: const Color(0xffe9ff93)),
                                                          label: Text(item.$2))
                                                  ]),
                                            if (answer != null)
                                              Wrap(
                                                  alignment:
                                                      WrapAlignment.center,
                                                  spacing: 12,
                                                  children: [
                                                    FilledButton.tonalIcon(
                                                        key: const Key(
                                                            'voice-yes'),
                                                        onPressed: () =>
                                                            answer!(true),
                                                        icon: const Icon(
                                                            Icons.check_circle,
                                                            color: Color(
                                                                0xff185a32)),
                                                        label: Text(
                                                            t('Yes', 'വേണം'))),
                                                    OutlinedButton.icon(
                                                        key: const Key(
                                                            'voice-no'),
                                                        style:
                                                            OutlinedButton.styleFrom(
                                                                foregroundColor:
                                                                    Colors
                                                                        .white),
                                                        onPressed: () =>
                                                            answer!(false),
                                                        icon: const Icon(Icons
                                                            .cancel_outlined),
                                                        label: Text(
                                                            t('No', 'വേണ്ട'))),
                                                  ]),
                                            if (answer == null &&
                                                budget != null)
                                              FilledButton.tonalIcon(
                                                onPressed: budget,
                                                icon: Icon(entering
                                                    ? Icons.dialpad
                                                    : Icons.calculate),
                                                label: Text(entering
                                                    ? t('Enter number',
                                                        'സംഖ്യ നൽകാം')
                                                    : t('Check profit',
                                                        'ലാഭം നോക്കാം')),
                                              ),
                                            if (tools != null)
                                              FilledButton.tonalIcon(
                                                  onPressed: tools,
                                                  icon: const Icon(
                                                      Icons.grid_view_rounded),
                                                  label: Text(t('All services',
                                                      'എല്ലാ സേവനങ്ങളും'))),
                                            if (settings != null)
                                              FilledButton.tonalIcon(
                                                  onPressed: settings,
                                                  icon: const Icon(
                                                      Icons.settings),
                                                  label: Text(t(
                                                      'Microphone settings',
                                                      'മൈക്ക് ക്രമീകരണം'))),
                                            if (online != null)
                                              FilledButton.tonalIcon(
                                                  onPressed: online,
                                                  icon: const Icon(
                                                      Icons.cloud_outlined),
                                                  label: Text(t(
                                                      'Repeat with Gemini',
                                                      'Gemini വഴി വീണ്ടും പറയാം'))),
                                            if (retry != null)
                                              FilledButton.tonalIcon(
                                                  onPressed: retry,
                                                  icon:
                                                      const Icon(Icons.refresh),
                                                  label: Text(t('Try again',
                                                      'വീണ്ടും ശ്രമിക്കാം'))),
                                            const SizedBox(height: 16),
                                            if (phase == VoicePhase.listening ||
                                                (phase == VoicePhase.paused &&
                                                    quickQuestion == null &&
                                                    !entering))
                                              Padding(
                                                padding: const EdgeInsets.only(
                                                    bottom: 12),
                                                child: Text(
                                                  t(
                                                    'Try: “Paddy price?” · “Open prices” · “Weather”',
                                                    'ചോദിക്കാം: “നെല്ല് വില?” · “വിലകൾ തുറക്കൂ” · “കാലാവസ്ഥ”',
                                                  ),
                                                  textAlign: TextAlign.center,
                                                  style: TextStyle(
                                                    color: Colors.white
                                                        .withValues(
                                                            alpha: 0.72),
                                                    fontSize: 13,
                                                  ),
                                                ),
                                              ),
                                          ]))))),
                      Padding(
                          padding: const EdgeInsets.only(bottom: 24, top: 12),
                          child: Row(
                              mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                              children: [
                                IconButton.filledTonal(
                                    tooltip: t('Replay', 'വീണ്ടും കേൾക്കാം'),
                                    style: IconButton.styleFrom(
                                      backgroundColor:
                                          Colors.white.withValues(alpha: 0.16),
                                      foregroundColor: Colors.white,
                                      disabledBackgroundColor:
                                          Colors.white.withValues(alpha: 0.08),
                                      disabledForegroundColor:
                                          Colors.white.withValues(alpha: 0.38),
                                    ),
                                    icon: const Icon(Icons.replay_rounded),
                                    onPressed: replay,
                                    iconSize: 28),
                                IconButton.filled(
                                    tooltip: action,
                                    style: IconButton.styleFrom(
                                        backgroundColor:
                                            const Color(0xffd4f793),
                                        foregroundColor:
                                            const Color(0xff113f31),
                                        minimumSize: const Size.square(74)),
                                    icon: Icon(
                                        listening ||
                                                phase == VoicePhase.connecting
                                            ? Icons.pause_rounded
                                            : Icons.mic_rounded,
                                        size: 36),
                                    onPressed: toggle),
                                IconButton.filled(
                                    style: IconButton.styleFrom(
                                        backgroundColor:
                                            const Color(0xff933b34),
                                        foregroundColor: Colors.white),
                                    tooltip: t('End call', 'അവസാനിപ്പിക്കൂ'),
                                    icon: const Icon(Icons.call_end_rounded),
                                    onPressed: close,
                                    iconSize: 28)
                              ]))
                    ])))));
  }
}
