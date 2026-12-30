import '../utils/farm_tool.dart';
import 'all_services_screen.dart';
import 'package:geolocator/geolocator.dart';
import '../widgets/farm_voice.dart';
import '../services/planting_cycle.dart';
import '../utils/soil_voice.dart';
import '../services/mic_turn.dart';
import '../services/cloud_speech.dart';
import '../utils/crop_guide.dart';
import '../utils/plot_budget.dart';
import '../utils/reply_style.dart';
import '../utils/plot_dialogue.dart';
import '../services/voice_navigation_service.dart';
import '../utils/farm_intent.dart';
import '../utils/crop_brief.dart';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import '../utils/localization.dart';
import '../core/app_state.dart';
import '../core/api_config.dart';
import '../services/tts_service.dart';
import '../i18n/translations.dart';
import 'package:speech_to_text/speech_to_text.dart' as stt;

import 'package:flutter_riverpod/flutter_riverpod.dart';

bool usableChatReply(Object? value, String question) {
  if (value is! String) return false;
  String normalize(String s) =>
      s.trim().toLowerCase().replaceFirst(RegExp(r'[.!? ]+$'), '');
  final text = normalize(value);
  return text != normalize(question) &&
      RegExp(r'[\p{L}\p{N}]', unicode: true).hasMatch(text) &&
      !RegExp(r'^(?:<|\[|\{|```|advisory unavailable:)').hasMatch(text) &&
      !const {
        'null',
        'none',
        'undefined',
        'n/a',
        'nan',
        'error',
        'ok',
        'no response',
        'no answer',
        'unknown',
        'sorry',
        "i don't know",
        'അറിയില്ല',
        'വിവരമില്ല'
      }.contains(text);
}

class AIAssistantScreen extends ConsumerStatefulWidget {
  final PlotDialogue? plotDialogue;
  final LocationState? voiceLocation;
  final bool startReview;
  final bool voiceFirst;
  final VoidCallback? onHarvest;
  final Future<void> Function(FarmTool)? onTool;
  final CropGuide? Function()? fieldGuide;
  final Future<String?> Function()? checkSoil;
  final String? Function()? screenSummary;
  final String Function()? fieldStatus;
  final http.Client? client;
  final String? plantedCrop;
  final String? initialQuestion;
  final String? initialAnswer;
  final CropBrief? brief;
  final CropGuide? guide;
  const AIAssistantScreen(
      {super.key,
      this.client,
      this.voiceFirst = false,
      this.plotDialogue,
      this.voiceLocation,
      this.startReview = false,
      this.onTool,
      this.onHarvest,
      this.checkSoil,
      this.fieldGuide,
      this.screenSummary,
      this.fieldStatus,
      this.brief,
      this.guide,
      this.plantedCrop,
      this.initialQuestion,
      this.initialAnswer});

  @override
  ConsumerState<AIAssistantScreen> createState() => _AIAssistantScreenState();
}

class _AIAssistantScreenState extends ConsumerState<AIAssistantScreen>
    with WidgetsBindingObserver {
  final TextEditingController questionController = TextEditingController();
  final ScrollController _scrollController = ScrollController();
  late stt.SpeechToText speech;
  CropBrief? get _brief => widget.guide?.current.brief ?? widget.brief;
  bool _voiceView = false;
  String? _notice;
  bool _micUnavailable = false;
  bool _cloudBusy = false;
  final _offers = <int>[];
  late final _budget =
      PlotBudget(AppState.language == 'Malayalam' || AppState.language == 'ml');
  bool _comparing = false;
  bool get _enteringAmount =>
      _comparing ||
      _budget.active ||
      widget.plotDialogue?.awaitingOffer == true;
  CropGuide? _field;
  bool isListening = false;
  MicTurn? _turn;
  int _silences = 0;
  bool _isLoading = false;

  final List<Map<String, dynamic>> _messages = [];

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _client = widget.client ?? http.Client();
    speech = stt.SpeechToText();
    _lastEstimate = _brief != null;
    final guide = widget.guide;
    if (guide != null) {
      final opening = '${guide.summary} ${guide.help}';
      final answer =
          guide.answer(widget.initialQuestion ?? '', opening) ?? opening;
      if (_brief != null) _conversation = FarmConversation(_brief!);
      _messages.add({'isUser': false, 'text': answer});
      _speak = _handsFree = !TTSService.isMuted;
      if (_handsFree) {
        WidgetsBinding.instance.addPostFrameCallback((_) async {
          if (mounted && _handsFree && _generation == 0) {
            await _readAndListen(answer, 0);
          }
        });
      }
      return;
    }
    final brief = _brief;
    if (brief != null) {
      _conversation = FarmConversation(brief);
      _messages.add({'isUser': false, 'text': brief.intro});
      _speak = _handsFree = !TTSService.isMuted;
      if (_handsFree) {
        WidgetsBinding.instance.addPostFrameCallback((_) async {
          if (!mounted || !_handsFree || _generation != 0) return;
          await _readAndListen(brief.intro, 0);
        });
      }
      return;
    }
    _welcome();
    if (widget.voiceFirst) {
      _voiceView = true;
      _handsFree = true;
      _speak = !TTSService.isMuted;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted || !_handsFree || _generation != 0) return;
        final intro = widget.startReview && _speak
            ? widget.plotDialogue?.answer('my farm')
            : null;
        if (intro == null) {
          startListening();
        } else {
          setState(() => _messages
              .add({'isUser': false, 'text': intro, 'localOnly': true}));
          _readAndListen(intro, 0);
        }
      });
    }
    if (widget.initialQuestion != null && widget.initialAnswer != null) {
      _messages.add({'isUser': true, 'text': widget.initialQuestion});
      _messages.add({'isUser': false, 'text': widget.initialAnswer});
      _speak = true;
      _scrollToBottom();
    } else if (widget.initialQuestion != null) {
      questionController.text = widget.initialQuestion!;
    }
  }

  bool _speak = false;
  bool _handsFree = false;
  bool _interruptible = false;
  String _playing = '';
  ReplyStyle _style = ReplyStyle.auto;
  bool _lastEstimate = false;
  bool _talking = false;
  FarmConversation? _conversation;
  int _micSession = 0;

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.hidden) {
      _endVoice();
    }
  }

  void _endVoice({bool keepQuestion = false}) {
    _generation++;
    _isLoading = false;
    _playing = '';
    if (!keepQuestion) {
      widget.plotDialogue?.clear();
      _comparing = false;
      _budget.clear();
      _offers.clear();
    }
    _micSession++;
    _turn?.close();
    _talking = false;
    if (isListening) stopListening();
    if (_speak) TTSService.stop();
    setState(() {
      _handsFree = false;
      _speak = false;
    });
  }

  int _generation = 0;

  late final http.Client _client;

  void _welcome() {
    _messages.add({
      'isUser': false,
      'text': L10n.get(
          'Hi! What’s happening on your farm today? You can talk or type, and we’ll take it one step at a time.',
          'നമസ്കാരം! ഇന്ന് കൃഷിയിടത്തിൽ എന്തൊക്കെയുണ്ട്? സംസാരിക്കാം, അല്ലെങ്കിൽ എഴുതാം. നമുക്ക് ഒരുമിച്ച് നോക്കാം.')
    });
  }

  @override
  void dispose() {
    _turn?.close();
    _generation++;
    WidgetsBinding.instance.removeObserver(this);
    if (widget.client == null) _client.close();
    if (isListening) speech.cancel();
    if (_speak) TTSService.stop();
    questionController.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  void _missedSpeech() {
    if (!mounted ||
        _talking ||
        !isListening ||
        ModalRoute.of(context)?.isCurrent != true) {
      return;
    }
    setState(() {
      if (_voiceView) {
        _notice = L10n.get('I missed that. Tap the mic and say it again.',
            'കേൾക്കാൻ കഴിഞ്ഞില്ല. മൈക്ക് തൊട്ട് ഒന്നുകൂടി പറയാമോ?');
        questionController.clear();
      }
      isListening = false;
      _handsFree = false;
    });
    if (_voiceView && _enteringAmount) {
      setState(() => _notice = null);
      if (_speak) {
        TTSService.speak(L10n.get('Tap the number pad or say the amount again.',
            'സംഖ്യ നൽകാം എന്ന ബട്ടൺ തൊടൂ. അല്ലെങ്കിൽ മൈക്ക് തൊട്ട് തുക വീണ്ടും പറയൂ.'));
      }
      return;
    }
    if (_speak && !_talking) {
      if (widget.plotDialogue?.awaitingAnswer == true) {
        setState(() => _notice = null);
        TTSService.speak(L10n.get(
            'You can tap the green tick for yes or the cross for no.',
            'വേണമെങ്കിൽ പച്ച ടിക്ക് തൊടൂ. വേണ്ടെങ്കിൽ കുരിശ് തൊടൂ.'));
        return;
      }
      TTSService.speak(L10n.get(
          _voiceView
              ? 'I missed that. Tap the mic to try again or open the grid and hold a picture to hear its name.'
              : 'I missed that. Tap the microphone to try again.',
          _voiceView
              ? 'കേട്ടില്ല. വീണ്ടും പറയാൻ മൈക്ക് തൊടൂ. അല്ലെങ്കിൽ സേവനങ്ങൾ തുറന്ന് ചിത്രത്തിൽ അമർത്തിപ്പിടിച്ചാൽ പേര് കേൾക്കാം.'
              : 'വ്യക്തമായി കേട്ടില്ല. വീണ്ടും പറയാൻ മൈക്ക് അമർത്തൂ.'));
    }
    if (_voiceView) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(L10n.get(
            'I missed that. Tap the mic to repeat, or choose a question.',
            'വ്യക്തമായി കേട്ടില്ല. മൈക്ക് അമർത്തി വീണ്ടും പറയൂ, അല്ലെങ്കിൽ ഒരു ചോദ്യം തിരഞ്ഞെടുക്കൂ.'))));
  }

  Future<void> startListening({bool duringReply = false}) async {
    if (_isLoading || isListening) return;
    if (questionController.text.trim().isNotEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
          content: Text('Send or clear your draft before speaking.')));
      return;
    }
    final session = ++_micSession;
    if (!duringReply) await TTSService.stop();
    if (!mounted || session != _micSession) return;
    try {
      final available = await speech.initialize();
      if (!mounted ||
          session != _micSession ||
          ModalRoute.of(context)?.isCurrent != true) {
        return;
      }
      if (!available) throw StateError('speech unavailable');
      setState(() {
        isListening = true;
        _notice = null;
        _micUnavailable = false;
        _speak = !TTSService.isMuted;
      });
      final generation = duringReply ? _generation : ++_generation;
      final turn = _turn = MicTurn();
      var partial = '';
      void submit(String words) {
        turn.close();
        _silences = 0;
        setState(() => isListening = false);
        if (const {'stop', 'stop listening', 'നിർത്തൂ', 'നിർത്തുക'}
            .contains(words.toLowerCase())) {
          questionController.clear();
          _endVoice();
          return;
        }
        _sendQuestion(words);
      }

      // Recover a question only from this listening session. Never execute
      // a tool request from an unfinished recognition result.
      bool recoverQuestion() {
        if (_enteringAmount ||
            PlotDialogue.mayContainPrice(partial) ||
            !_voiceView ||
            _talking ||
            !isListening ||
            ModalRoute.of(context)?.isCurrent != true ||
            (partial.split(RegExp(r'\s+')).length < 3 &&
                widget.plotDialogue?.shortFollowUp(partial) != true) ||
            FarmTool.requested(CropGuide.clean(partial)) != null) {
          return false;
        }
        submit(partial);
        return true;
      }

      turn.bind(speech, (error) async {
        if (!mounted || session != _micSession || generation != _generation) {
          return;
        }
        final quiet = error == null ||
            error.contains('no_match') ||
            error.contains('speech_timeout');
        if (quiet && recoverQuestion()) return;
        if (!quiet && !_talking) {
          final message = error.contains('language')
              ? L10n.get(
                  'Check that your phone supports speech recognition in the selected language.',
                  'തിരഞ്ഞെടുത്ത ഭാഷയിൽ ശബ്ദം തിരിച്ചറിയാൻ ഫോണിന് കഴിയുമോ എന്ന് പരിശോധിക്കൂ.')
              : error.contains('network')
                  ? L10n.get(
                      'Check your internet connection and tap the mic again.',
                      'ഇന്റർനെറ്റ് കണക്ഷൻ പരിശോധിച്ച് വീണ്ടും മൈക്ക് തൊടൂ.')
                  : L10n.get(
                      'Check microphone access and speech recognition on your phone.',
                      'ഫോണിൽ മൈക്കിനും ശബ്ദം തിരിച്ചറിയാനും അനുമതിയുണ്ടോ എന്ന് നോക്കൂ.');
          setState(() {
            isListening = false;
            _handsFree = false;
            _micUnavailable = error.contains('permission');
            _notice = message;
            if (_voiceView) questionController.clear();
          });
          if (_speak) TTSService.speak(message);
          if (!_voiceView) {
            ScaffoldMessenger.of(context)
                .showSnackBar(SnackBar(content: Text(message)));
          }
          return;
        }
        if (quiet &&
            !_talking &&
            _handsFree &&
            questionController.text.isEmpty &&
            _silences++ < 2) {
          setState(() => isListening = false);
          if (_silences == 1 && widget.guide != null && !_talking && _speak) {
            await TTSService.speak(widget.guide!.t(
                'I am listening. Say repeat or help.',
                'ഞാൻ കേൾക്കുന്നുണ്ട്. വീണ്ടും, അല്ലെങ്കിൽ സഹായം എന്ന് പറയൂ.'));
          } else {
            await Future<void>.delayed(const Duration(milliseconds: 450));
          }
          if (mounted &&
              session == _micSession &&
              generation == _generation &&
              _handsFree &&
              ModalRoute.of(context)?.isCurrent == true &&
              questionController.text.isEmpty) {
            await startListening();
          }
          return;
        }
        _missedSpeech();
        setState(() => isListening = false);
      });

      await speech.listen(
          onSoundLevelChange: turn.sound,
          listenOptions: MicTurn.options(supportedLanguages
                  .where((item) =>
                      item.englishName == AppState.language ||
                      item.code == AppState.language)
                  .map((item) => item.speechLocale)
                  .firstOrNull ??
              'en_IN'),
          onResult: (result) {
            if (!mounted ||
                !turn.active ||
                session != _micSession ||
                generation != _generation) {
              return;
            }
            if (duringReply &&
                _talking &&
                replyEcho(_playing, result.recognizedWords)) {
              if (result.finalResult) {
                turn.close();
                setState(() => isListening = false);
              }
              return;
            }
            if (_talking && result.recognizedWords.trim().isNotEmpty) {
              _talking = false;
              TTSService.stop();
            }
            final words = result.recognizedWords.trim();
            if (words.isNotEmpty) {
              partial = words;
              questionController.text = words;
            }
            if (!result.finalResult) return;
            if (words.isNotEmpty) {
              submit(words);
            } else if (!recoverQuestion()) {
              turn.close();
              _missedSpeech();
            }
          });
    } catch (_) {
      if (!mounted || session != _micSession) return;
      _turn?.close();
      setState(() {
        isListening = false;
        _handsFree = false;
      });
      if (_speak && !duringReply && ModalRoute.of(context)?.isCurrent == true) {
        TTSService.speak(L10n.get(
            'The microphone is unavailable. Check microphone access in settings.',
            'മൈക്ക് ലഭ്യമല്ല. ഫോണിലെ ക്രമീകരണങ്ങളിൽ മൈക്കിന് അനുമതി ഉണ്ടോ എന്ന് നോക്കൂ.'));
      }
      if (_voiceView) {
        _micUnavailable = true;
        setState(() => _notice = L10n.get(
            'I can’t hear you yet. Check microphone access and speech recognition on this phone, then tap the mic.',
            'ശബ്ദം കേൾക്കുന്നില്ല. ഫോണിൽ മൈക്കിനും ശബ്ദം തിരിച്ചറിയാനും അനുമതിയുണ്ടോ എന്ന് നോക്കൂ. വീണ്ടും മൈക്ക് തൊടൂ.'));
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(L10n.get(
              'Microphone unavailable. Tap a question or type.',
              'മൈക്ക് ലഭ്യമല്ല. ചോദ്യം തിരഞ്ഞെടുക്കുക അല്ലെങ്കിൽ എഴുതുക.'))));
    }
  }

  Future<void> stopListening() async {
    _turn?.close();
    _micSession++;
    _generation++;
    await speech.cancel();
    if (mounted) setState(() => isListening = false);
  }

  Future<void> _repeatOnline() async {
    if (_cloudBusy || isListening || _isLoading) return;
    final session = ++_micSession;
    setState(() => _cloudBusy = true);
    await TTSService.stop();
    if (!mounted) return;
    final words = session == _micSession
        ? await CloudSpeech.retry(
            context,
            TTSService.getLocaleForLanguage(AppState.language)
                .replaceAll('-', '_'))
        : null;
    if (!mounted) return;
    setState(() => _cloudBusy = false);
    if (session != _micSession || ModalRoute.of(context)?.isCurrent != true) {
      return;
    }
    if (words == null || words.isEmpty) {
      setState(() => _notice = L10n.get(
          'No online transcript. Tap the microphone or choose a service.',
          'ഓൺലൈനിൽ വാക്കുകൾ കിട്ടിയില്ല. മൈക്ക് തൊടൂ അല്ലെങ്കിൽ സേവനം തിരഞ്ഞെടുക്കൂ.'));
      return;
    }
    setState(() {
      _notice = null;
      _handsFree = true;
      _speak = !TTSService.isMuted;
    });
    await _sendQuestion(words);
  }

  String? _compareOffers(String question) {
    if (const {
      'compare offers',
      'compare buyers',
      'which buyer pays more',
      'ആരാണ് കൂടുതൽ തരുന്നത്',
      'വില താരതമ്യം ചെയ്യൂ',
      'വില താരതമ്യം ചെയ്യാം',
      'vila tharathamyam cheyyam'
    }.contains(CropGuide.clean(question))) {
      _offers.clear();
      _comparing = true;
      return L10n.get(
          'For the whole lot, how many rupees will the first buyer pay? Say one whole number.',
          'മുഴുവൻ വിളയ്ക്കും ആദ്യ വാങ്ങുന്നയാൾ എത്ര രൂപ തരും? ഒരു തുക പറയൂ.');
    }
    if (!_comparing) return null;
    final digits = question
        .toLowerCase()
        .replaceFirst(RegExp(r'^(zero|പൂജ്യം|poojyam)[.!]?$'), '0')
        .replaceAllMapped(
            RegExp(r'[൦-൯]'), (m) => (m[0]!.codeUnitAt(0) - 0x0D66).toString());
    final amount = RegExp(
            r'^(?:₹\s*)?([0-9]+|[0-9]{1,3}(?:,[0-9]{2})*,[0-9]{3})\s*(?:rupees|രൂപ)?[.!]?$')
        .firstMatch(digits);
    if (amount == null) {
      if (RegExp(r'\d|[൦-൯]').hasMatch(question)) {
        return L10n.get(
            'Please say just one whole amount in rupees for the whole lot.',
            'മുഴുവൻ വിളയ്ക്കുമുള്ള തുക രൂപയിൽ ഒറ്റ സംഖ്യയായി പറയൂ.');
      }
      _comparing = false;
      _offers.clear();
      return null;
    }
    final value = int.tryParse(amount[1]!.replaceAll(',', ''));
    if (value == null ||
        value > 1000000000 ||
        (_offers.length.isEven && value == 0)) {
      return L10n.get('Please check that amount and say it again.',
          'തുക പരിശോധിച്ച് വീണ്ടും പറയൂ.');
    }
    _offers.add(value);
    if (_offers.length == 2) {
      return L10n.get(
          'For the same lot, how many rupees will the second buyer pay?',
          'അതേ അളവിന് രണ്ടാമത്തെ വാങ്ങുന്നയാൾ എത്ര രൂപ തരും?');
    }
    if (_offers.length < 4) {
      return L10n.get(
          'For $value rupees, what is the total transport cost and deductions? Say zero if none.',
          '$value രൂപയ്ക്ക് വണ്ടിക്കൂലിയും കിഴിവുകളും കൂടി എത്ര രൂപ? ഇല്ലെങ്കിൽ പൂജ്യം പറയൂ.');
    }
    final first = _offers[0] - _offers[1], second = _offers[2] - _offers[3];
    _comparing = false;
    _offers.clear();
    final difference = (first - second).abs();
    final best = first <= 0 && second <= 0
        ? L10n.get(
            'Neither leaves money after selling costs. Ask for another offer.',
            'വിൽപ്പനച്ചെലവ് കഴിഞ്ഞാൽ രണ്ടിലും തുക ബാക്കിയില്ല. വേറെ വില ചോദിക്കൂ.')
        : first == second
            ? L10n.get('Both are equal.', 'രണ്ടും തുല്യമാണ്.')
            : first > second
                ? L10n.get('The first pays $difference rupees more.',
                    'ആദ്യത്തേതിൽ $difference രൂപ കൂടുതൽ കിട്ടും.')
                : L10n.get('The second pays $difference rupees more.',
                    'രണ്ടാമത്തേതിൽ $difference രൂപ കൂടുതൽ കിട്ടും.');
    return L10n.get(
        'After selling costs, the first leaves $first rupees and the second $second rupees. $best Growing costs still need to come off.',
        'വിൽപ്പനച്ചെലവ് കഴിഞ്ഞ് ആദ്യത്തേതിൽ $first രൂപയും രണ്ടാമത്തേതിൽ $second രൂപയും ബാക്കി. $best കൃഷിച്ചെലവ് കൂടി കുറയ്ക്കണം.');
  }

  Future<void> _sendQuestion(String text) async {
    final question = text.trim();
    if (question.isEmpty || _isLoading || isListening) return;
    final q = CropGuide.clean(question);
    questionController.clear();
    final localTurn =
        !_comparing && !_budget.active && (_voiceView || widget.voiceFirst)
            ? widget.plotDialogue?.answer(question)
            : null;
    final startComparison =
        widget.plotDialogue?.takeComparisonRequest() == true;
    final tool =
        !startComparison && localTurn == null && !PlotBudget.requested(question)
            ? FarmTool.requested(q)
            : null;
    if (tool != null && !SoilVoice.requested(q) && !CropGuide.opens(q)) {
      if (tool == FarmTool.harvest && widget.onHarvest == null) {
        _notice = L10n.get('Choose your field before recording the harvest.',
            'വിളവ് ചേർക്കാൻ ആദ്യം കൃഷിയിടം തിരഞ്ഞെടുക്കൂ.');
        setState(() {});
        await _readAndListen(_notice!, _generation);
        return;
      }
      _pauseVoice(keepQuestion: tool == FarmTool.chat);
      if (tool == FarmTool.chat) {
        setState(() => _voiceView = false);
        _scrollToBottom();
        return;
      }
      if (tool == FarmTool.harvest) {
        widget.onHarvest!();
      } else if (widget.onTool != null) {
        await widget.onTool!(tool);
      } else {
        await Navigator.push(
            context,
            MaterialPageRoute(
                builder: (_) => farmDestination(tool,
                    planted: widget.plantedCrop, harvest: widget.onHarvest)));
      }
      return;
    }
    if (_voiceView &&
        const {'help', 'what can you do', 'സഹായം', 'എന്തൊക്കെ ചെയ്യാം'}
            .contains(q)) {
      final hint = L10n.get(
          'Ask about your field, or say show my orders, open the farm map, or show all services.',
          'കൃഷിയെക്കുറിച്ച് എന്തും ചോദിക്കാം. ഓർഡറുകൾ കാണിക്കൂ, മാപ്പ് തുറക്കൂ, അല്ലെങ്കിൽ എല്ലാ സേവനങ്ങളും കാണിക്കൂ എന്നും പറയാം.');
      setState(() => _messages.add({'isUser': false, 'text': hint}));
      await _readAndListen(hint, _generation);
      return;
    }
    if (widget.fieldGuide != null) {
      final crop = declaredPlanting(question);
      if (crop != null && Navigator.canPop(context)) {
        _endVoice();
        Navigator.pop(context, crop);
        return;
      }
    }
    final wantsGuide = CropGuide.opens(q) ||
        const {
          'what should i plant next',
          'which crop should i grow',
          'എന്ത് നടാം',
          'ഏത് വിള നടണം',
          'എന്ത് കൃഷി ചെയ്യാം'
        }.contains(q);
    if (wantsGuide && widget.guide == null) {
      _field ??= widget.fieldGuide?.call();
    }
    final guide = widget.guide ?? _field;
    if (_voiceView && guide != null && _field != null && wantsGuide) {
      _conversation = guide.current.brief == null
          ? null
          : FarmConversation(guide.current.brief!);
    }
    if (guide != null || _voiceView || widget.voiceFirst) {
      final command = VoiceNavigationService.parseCommand(q);
      if (command == VoiceCommand.goBack ||
          const {'go back', 'back', 'തിരിച്ചു പോകൂ', 'തിരികെ', 'പിന്നോട്ട്'}
              .contains(q)) {
        _endVoice();
        Navigator.maybePop(context);
        return;
      }
      if (command == VoiceCommand.stopSpeaking ||
          const {'stop', 'നിർത്തൂ'}.contains(q)) {
        _endVoice();
        return;
      }
      if (localTurn == null &&
          command != null &&
          const {
            VoiceCommand.openMarket,
            VoiceCommand.openWeather,
            VoiceCommand.openFarmMap,
            VoiceCommand.openProfitPlanner,
            VoiceCommand.openProfile,
            VoiceCommand.openSchemes,
            VoiceCommand.openCommunity,
            VoiceCommand.openCropPlanner,
            VoiceCommand.openProducts,
            VoiceCommand.openOrders,
            VoiceCommand.openAlerts
          }.contains(command) &&
          !CropGuide.opens(q) &&
          RegExp(r'^(open |show |go to |തുറക്കൂ )| തുറക്കൂ$').hasMatch(q)) {
        _endVoice();
        await VoiceNavigationService.executeCommand(
            context: context, command: command, ref: ref);
        return;
      }
    }
    final generation = ++_generation;
    if (_talking) {
      _talking = false;
      await TTSService.stop();
      if (!mounted || generation != _generation) return;
    }
    final history = _messages
        .skip(_brief == null && guide == null ? 1 : 0)
        .where((m) => m['failed'] != true)
        .toList();
    final shareable = history.where((m) => m['localOnly'] != true).toList();
    final recent = shareable.length > 10
        ? shareable.sublist(shareable.length - 10)
        : shareable;
    questionController.clear();
    setState(() {
      _messages.add({'isUser': true, 'text': question});
      _isLoading = true;
    });
    _scrollToBottom();
    String answer;
    var localOnly = false;
    bool failed = false;
    try {
      final previous = guide?.index;
      final last = history
          .where((m) => m['isUser'] == false)
          .lastOrNull?['text'] as String?;
      String? guided;
      final command = VoiceNavigationService.parseCommand(q);
      final farmReview =
          RegExp(r'my farm|ente krishi|എന്റെ കൃഷി').hasMatch(q) &&
              RegExp(r'how is|how.s|doing|എങ്ങനെ|എങ്ങന|engh?ane|enghne|pokunnu')
                  .hasMatch(q);
      if (PlotBudget.requested(question)) {
        _comparing = false;
        _offers.clear();
      }
      final comparison = _budget.reply(question) ??
          _compareOffers(startComparison ? 'compare offers' : question);
      if (localTurn != null) {
        localOnly = true;
        _messages.last['localOnly'] = true;
        guided = await widget.plotDialogue!.resolve(localTurn);
        if (!mounted || generation != _generation) return;
      } else if (comparison != null) {
        localOnly = true;
        _messages.last['localOnly'] = true;
        guided = comparison;
      } else if (farmReview &&
          widget.fieldStatus != null &&
          RegExp(r'profit|labham|laabham|ലാഭ').hasMatch(q)) {
        localOnly = true;
        _messages.last['localOnly'] = true;
        guided = [
          widget.fieldStatus!(),
          L10n.get('For two buyers, say “compare offers”.',
              'രണ്ട് വാങ്ങുന്നവരുണ്ടെങ്കിൽ “വില താരതമ്യം ചെയ്യാം” എന്ന് പറയൂ.'),
        ].join(' ');
      } else if (widget.checkSoil != null && SoilVoice.requested(q)) {
        guided = await widget.checkSoil!();
        if (!mounted || generation != _generation) return;
      } else if (command == VoiceCommand.readScreen &&
          widget.screenSummary != null) {
        guided = widget.screenSummary!();
        if (guided?.trim().isEmpty == true) guided = null;
      } else if (const {
        'repeat',
        'say that again',
        'വീണ്ടും',
        'ഒന്നുകൂടി',
        'വീണ്ടും പറയൂ'
      }.contains(q)) {
        guided = last;
      } else if (guide != null) {
        guided = guide.answer(
            wantsGuide && !CropGuide.opens(q) ? 'best crop' : question,
            last ?? guide.summary);
        if (_voiceView && guided != null && guided.endsWith(guide.help)) {
          guided =
              guided.substring(0, guided.length - guide.help.length).trim();
        }
      }
      if (_field != null && previous != guide?.index) {
        _conversation = guide?.current.brief == null
            ? null
            : FarmConversation(guide!.current.brief!);
      }
      if (widget.guide != null && previous != guide?.index) {
        _messages.removeRange(0, _messages.length - 1);
        _conversation = _brief == null ? null : FarmConversation(_brief!);
      }
      final requested = ReplyStyle.requested(q);
      if (requested != null) _style = requested;
      final guarded =
          (_brief ?? _field?.current.brief)?.fixedEstimateReply(question);
      final estimate = guided == null &&
          guarded == null &&
          _conversation != null &&
          (ReplyStyle.estimateQuestion(q) ||
              (_lastEstimate && ReplyStyle.restatesLast(q)));
      final direct = estimate && _style != ReplyStyle.auto
          ? _conversation!
              .explainEstimate(detailed: _style == ReplyStyle.detail)
          : guided ?? guarded ?? _conversation?.answer(question);
      _lastEstimate = estimate ||
          (previous != guide?.index && _brief != null) ||
          (direct != null &&
              direct.contains('₹') &&
              (direct.contains('left') ||
                  direct.contains('lose') ||
                  direct.contains('മിച്ചം') ||
                  direct.contains('നഷ്ടം')));
      if (direct != null) {
        answer = direct;
      } else {
        final place = widget.voiceLocation ?? AppState.advisoryLocation;
        final hasFix = place.latitude != 0 && place.longitude != 0;
        final response = await _client
            .post(Uri.parse('${ApiConfig.baseUrl}/api/v1/advisory/chat'),
                headers: {'Content-Type': 'application/json'},
                body: jsonEncode({
                  'question': question,
                  'reply_style': _style.name,
                  if ((_brief ?? _field?.current.brief)?.scenario != null)
                    'farm_conversation': true,
                  if (_voiceView) 'voice_mode': true,
                  'language': AppState.language,
                  'district': place.district,
                  'state': place.state,
                  if (hasFix) 'latitude': place.latitude,
                  if (hasFix) 'longitude': place.longitude,
                  if (widget.plantedCrop != null &&
                      widget.plantedCrop!.length <= 120)
                    'planted_crop': widget.plantedCrop,
                  'history': [
                    for (final m in recent)
                      {
                        'role': m['isUser'] == true ? 'user' : 'assistant',
                        'text': String.fromCharCodes(
                            (m['text'] as String).runes.take(4000))
                      }
                  ]
                }))
            .timeout(const Duration(seconds: 30));
        if (!mounted || generation != _generation) return;
        if (response.statusCode != 200) throw StateError('chat unavailable');
        final body = jsonDecode(utf8.decode(response.bodyBytes));
        final intent = FarmIntent.values
            .where((v) => v.name == body['farm_intent'])
            .firstOrNull;
        final local = intent == null ? null : _conversation?.respondTo(intent);
        final raw = body['answer'];
        if (body['farm_intent'] == 'clarify' && _conversation != null) {
          answer = _conversation!.clarify();
        } else if (local != null) {
          answer = local;
        } else if (usableChatReply(raw, question)) {
          answer = (raw as String).trim();
        } else if (_conversation != null) {
          answer = _conversation!.clarify();
        } else {
          answer = L10n.get(
              'Could you tell me the crop and what happened? You can also tap Weather or Market.',
              'ഏത് വിളയാണ്? എന്താണ് സംഭവിച്ചത്? കാലാവസ്ഥയോ വിപണിയോ തിരഞ്ഞെടുക്കാം.');
        }
      }
    } catch (_) {
      failed = true;
      answer = _conversation?.clarify(offline: true) ??
          L10n.get(
              'I couldn’t connect. Your question is still here. Tap retry when you’re ready.',
              'ബന്ധപ്പെടാനായില്ല. ചോദ്യം ഇവിടെ തന്നെയുണ്ട്. വീണ്ടും ശ്രമിക്കൂ.');
    }
    if (!mounted || generation != _generation) return;
    setState(() {
      if (failed) _messages.last['failed'] = true;
      _messages.add({
        'isUser': false,
        'text': answer,
        if (localOnly) 'localOnly': true,
        'failed': failed,
        if (failed) 'retry': question
      });
      _isLoading = false;
    });
    _scrollToBottom();
    if (_voiceView && !_speak && _handsFree) {
      setState(() => _handsFree = false);
    }
    if (failed && _voiceView) {
      if (_speak) await _readAndListen(answer, generation);
      return;
    }
    if (failed && _handsFree && _conversation == null) _endVoice();
    if (_speak && (!failed || _conversation != null)) {
      await _readAndListen(answer, generation);
    }
  }

  Future<void> _readAndListen(String answer, int generation) async {
    final brief = _brief;
    final spoken = brief == null
        ? answer
        : answer
            .replaceAll(RegExp(r',(?=[0-9])'), '')
            .replaceAllMapped(RegExp(r'₹([0-9]+(?:[.][0-9]+)?)'), (m) {
            final number = m[1]!.replaceFirst(RegExp(r'[.]00$'), '');
            return brief.ml ? '$number രൂപ' : '$number rupees';
          });
    if (!mounted ||
        generation != _generation ||
        !_speak ||
        ModalRoute.of(context)?.isCurrent != true) {
      return;
    }
    _playing = spoken;
    if (_interruptible && _handsFree) {
      await startListening(duringReply: true);
      if (!mounted ||
          generation != _generation ||
          !_speak ||
          questionController.text.isNotEmpty) {
        return;
      }
    }
    setState(() => _talking = true);
    await TTSService.speak(spoken, language: AppState.language);
    if (TTSService.unavailableLocale.value != null && mounted) {
      setState(() => _notice = L10n.get(
          'Your phone does not have a voice installed for this language. You can still read the reply or install a voice in phone settings.',
          'ഈ ഭാഷയ്ക്കുള്ള ശബ്ദം ഫോണിൽ ലഭ്യമല്ല. മറുപടി വായിക്കാം അല്ലെങ്കിൽ ഫോൺ ക്രമീകരണങ്ങളിൽ ശബ്ദം ഇൻസ്റ്റാൾ ചെയ്യാം.'));
    }
    if (!mounted || generation != _generation) return;
    setState(() => _talking = false);
    if (isListening && questionController.text.isEmpty) {
      _turn?.close();
      _micSession++;
      setState(() => isListening = false);
      await speech.cancel();
    }
    if (mounted &&
        generation == _generation &&
        _handsFree &&
        !TTSService.isMuted &&
        ModalRoute.of(context)?.isCurrent == true &&
        questionController.text.isEmpty &&
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed) {
      await startListening();
    }
  }

  Future<void> _answerTap(bool yes) async {
    if (_isLoading ||
        _cloudBusy ||
        widget.plotDialogue?.awaitingAnswer != true) {
      return;
    }
    final generation = ++_generation;
    _micSession++;
    _turn?.close();
    final cancel = isListening;
    setState(() {
      isListening = false;
      _talking = false;
      _notice = null;
      _silences = 0;
      _speak = !TTSService.isMuted;
      questionController.clear();
    });
    await TTSService.stop();
    if (cancel) await speech.cancel();
    if (!mounted ||
        generation != _generation ||
        ModalRoute.of(context)?.isCurrent != true) {
      return;
    }
    await _sendQuestion(
        yes ? L10n.get('yes', 'വേണം') : L10n.get('no', 'വേണ്ട'));
  }

  Future<void> _resumeVoice({String? replay}) async {
    if (_isLoading) return;
    final generation = ++_generation;
    _micSession++;
    _turn?.close();
    final cancel = isListening;
    setState(() {
      _voiceView = true;
      _silences = 0;
      _notice = null;
      _handsFree = true;
      _speak = !TTSService.isMuted;
      isListening = false;
      _talking = false;
      questionController.clear();
    });
    if (cancel) await speech.cancel();
    await TTSService.stop();
    if (!mounted || generation != _generation || !_handsFree) return;
    if (replay != null && _speak) {
      await _readAndListen(replay, generation);
    } else {
      await startListening();
    }
  }

  Future<void> _budgetTap() async {
    var input = 'check profit';
    if (_enteringAmount) {
      final value = await showDialog<String>(
        context: context,
        builder: (dialog) => AlertDialog(
          title: Text(widget.plotDialogue?.awaitingOffer == true
              ? L10n.get(
                  'Buyer’s price per kilo (₹)', 'കിലോയ്ക്ക് കിട്ടുന്ന വില (₹)')
              : _comparing
                  ? _messages.last['text'] as String
                  : _budget.prompt),
          content: TextField(
            autofocus: true,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            textInputAction: TextInputAction.done,
            onSubmitted: (s) => Navigator.pop(dialog, s),
          ),
        ),
      );
      if (!mounted ||
          !_enteringAmount ||
          value == null ||
          value.trim().isEmpty) {
        return;
      }
      input = value.trim();
    }
    setState(() {
      _notice = null;
      _speak = !TTSService.isMuted;
      _handsFree = false;
    });
    await _sendQuestion(input);
  }

  void _pauseVoice({bool keepQuestion = false}) {
    if (isListening) questionController.clear();
    _endVoice(keepQuestion: keepQuestion);
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        _scrollController.animateTo(
          _scrollController.position.maxScrollExtent,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Widget _chatBubble(Map<String, dynamic> msg) {
    final isUser = msg['isUser'] as bool;
    final bubble = Container(
      margin: const EdgeInsets.symmetric(vertical: 5),
      padding: const EdgeInsets.symmetric(horizontal: 15, vertical: 12),
      constraints: BoxConstraints(
        maxWidth: MediaQuery.of(context).size.width * (isUser ? 0.78 : 0.76),
      ),
      decoration: BoxDecoration(
        gradient: isUser
            ? const LinearGradient(
                colors: [Color(0xFF142A20), Color(0xFF1E5638)],
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
              )
            : null,
        color: isUser ? null : Colors.white,
        borderRadius: BorderRadius.only(
          topLeft: const Radius.circular(18),
          topRight: const Radius.circular(18),
          bottomLeft: Radius.circular(isUser ? 18 : 6),
          bottomRight: Radius.circular(isUser ? 6 : 18),
        ),
        border: isUser ? null : Border.all(color: const Color(0xFFD7E8DC)),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: isUser ? 0.10 : 0.04),
            blurRadius: 8,
            offset: const Offset(0, 3),
          ),
        ],
      ),
      child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(msg['text'] as String,
                style: TextStyle(
                    color: isUser ? Colors.white : const Color(0xFF15291E),
                    fontSize: 14.5,
                    height: 1.45)),
            if (msg['retry'] != null) ...[
              const SizedBox(height: 6),
              TextButton.icon(
                  style: TextButton.styleFrom(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    backgroundColor: const Color(0xFFE8F5E9),
                    foregroundColor: const Color(0xFF1B5E20),
                    minimumSize: Size.zero,
                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                  ),
                  onPressed:
                      _isLoading ? null : () => _sendQuestion(msg['retry']),
                  icon: const Icon(Icons.refresh_rounded, size: 15),
                  label: const Text('Retry',
                      style: TextStyle(fontWeight: FontWeight.w700))),
            ],
          ]),
    );

    if (isUser) {
      return Align(alignment: Alignment.centerRight, child: bubble);
    }

    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          Container(
            width: 30,
            height: 30,
            margin: const EdgeInsets.only(right: 8, bottom: 6),
            decoration: BoxDecoration(
              color: const Color(0xFF12251D),
              borderRadius: BorderRadius.circular(10),
            ),
            child: const Icon(Icons.eco_rounded,
                size: 16, color: Color(0xFFFFC107)),
          ),
          Flexible(child: bubble),
        ],
      ),
    );
  }

  Widget _quickChip(String title, String question) {
    return Padding(
      padding: const EdgeInsets.only(right: 8),
      child: ActionChip(
        elevation: 0,
        backgroundColor: Colors.white,
        side: const BorderSide(color: Color(0xFFCDE2D3)),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        avatar:
            const Icon(Icons.auto_awesome, size: 14, color: Color(0xFF1B5E20)),
        label: Text(title,
            style: const TextStyle(
                color: Color(0xFF12251D),
                fontSize: 12.5,
                fontWeight: FontWeight.w600)),
        onPressed: () async {
          _micSession++;
          if (isListening) await stopListening();
          if (!mounted || _isLoading) return;
          if (_speak) await TTSService.stop();
          if (mounted) _sendQuestion(question);
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    final farmDistrict = AppState.activeFarm.district.trim();
    final planted = widget.plantedCrop?.trim();

    if (_voiceView) {
      final last = _messages.last['text'] as String;
      final phase = _talking
          ? VoicePhase.speaking
          : _isLoading
              ? VoicePhase.thinking
              : isListening
                  ? VoicePhase.listening
                  : _handsFree
                      ? VoicePhase.connecting
                      : VoicePhase.paused;
      return ValueListenableBuilder<TextEditingValue>(
          valueListenable: questionController,
          builder: (_, draft, child) => FarmVoice(
              answer: widget.plotDialogue?.awaitingAnswer == true &&
                      !_cloudBusy &&
                      !_isLoading
                  ? _answerTap
                  : null,
              interruptible: _interruptible,
              live: () async {
                if (_interruptible) {
                  setState(() => _interruptible = false);
                  if (_talking && isListening) {
                    _turn?.close();
                    _micSession++;
                    setState(() => isListening = false);
                    await speech.cancel();
                  }
                  return;
                }
                questionController.clear();
                _endVoice(keepQuestion: true);
                final enable = await showDialog<bool>(
                    context: context,
                    builder: (ctx) => AlertDialog(
                            title: Text(L10n.get('Interrupt by voice?',
                                'ഇടയ്ക്ക് സംസാരിക്കണോ?')),
                            content: Text(L10n.get(
                                'The microphone will listen during replies. Use headphones to avoid echo. You can always tap to interrupt.',
                                'മറുപടി പറയുമ്പോഴും മൈക്ക് കേൾക്കും. പ്രതിധ്വനി ഒഴിവാക്കാൻ ഹെഡ്ഫോൺ ഉപയോഗിക്കൂ. തൊട്ടും ഇടയ്ക്ക് പറയാം.')),
                            actions: [
                              TextButton(
                                  onPressed: () => Navigator.pop(ctx, false),
                                  child: Text(L10n.get('Cancel', 'വേണ്ട'))),
                              FilledButton(
                                  onPressed: () => Navigator.pop(ctx, true),
                                  child: Text(L10n.get('Enable', 'തുടങ്ങാം'))),
                            ]));
                if (!mounted ||
                    !context.mounted ||
                    ModalRoute.of(context)?.isCurrent != true ||
                    WidgetsBinding.instance.lifecycleState !=
                        AppLifecycleState.resumed) {
                  return;
                }
                setState(() => _interruptible = enable == true);
                if (enable == true) await _resumeVoice();
              },
              ml: AppState.language == 'Malayalam' || AppState.language == 'ml',
              place: farmDistrict,
              phase: phase,
              online: phase == VoicePhase.paused &&
                      _notice != null &&
                      !_micUnavailable &&
                      !_cloudBusy
                  ? _repeatOnline
                  : null,
              caption: _notice ??
                  (draft.text.isNotEmpty
                      ? draft.text
                      : _messages.length == 1
                          ? L10n.get('What’s on your mind today?',
                              'ഇന്ന് എന്താണ് പറയാനുള്ളത്?')
                          : last),
              budget: phase == VoicePhase.paused &&
                      !_cloudBusy &&
                      !_isLoading &&
                      (_enteringAmount || widget.plotDialogue == null)
                  ? _budgetTap
                  : null,
              entering: _enteringAmount,
              tools: phase == VoicePhase.paused
                  ? () {
                      _pauseVoice();
                      if (widget.onTool != null) {
                        widget.onTool!(FarmTool.services);
                      } else {
                        Navigator.push(
                            context,
                            MaterialPageRoute(
                                builder: (_) => AllServicesScreen(
                                    planted: widget.plantedCrop,
                                    harvest: widget.onHarvest)));
                      }
                    }
                  : null,
              settings: _micUnavailable && _notice != null
                  ? () async {
                      try {
                        await Geolocator.openAppSettings();
                      } catch (_) {
                        if (mounted) {
                          setState(() => _notice = L10n.get(
                              'Open Settings, Apps, Agry-Key, Permissions, Microphone.',
                              'ഫോണിലെ ക്രമീകരണങ്ങളിൽ ആപ്പിന്റെ മൈക്ക് അനുമതി നോക്കൂ.'));
                        }
                      }
                    }
                  : null,
              retry: !_isLoading &&
                      !isListening &&
                      !_talking &&
                      _messages.last['retry'] is String
                  ? () {
                      setState(() {
                        _handsFree = true;
                        _speak = !TTSService.isMuted;
                        _notice = null;
                      });
                      _sendQuestion(_messages.last['retry'] as String);
                    }
                  : null,
              toggle: () {
                if (_cloudBusy) return;
                if (_talking) {
                  _resumeVoice();
                  return;
                }
                if (_isLoading) {
                  _generation++;
                  _messages.last['failed'] = true;
                  _isLoading = false;
                  _resumeVoice();
                  return;
                }
                if (isListening || phase == VoicePhase.connecting) {
                  _pauseVoice(keepQuestion: true);
                  return;
                }
                _resumeVoice();
              },
              replay: _isLoading || TTSService.isMuted || _messages.length == 1
                  ? null
                  : () => _resumeVoice(replay: last),
              chat: () {
                _pauseVoice(keepQuestion: true);
                setState(() => _voiceView = false);
                _scrollToBottom();
              },
              close: () {
                _pauseVoice();
                Navigator.maybePop(context);
              }));
    }
    return Scaffold(
      backgroundColor: const Color(0xFFF4F9F5),
      appBar: AppBar(
        backgroundColor: const Color(0xFF12251D),
        foregroundColor: Colors.white,
        elevation: 0,
        title: Row(
          children: [
            Container(
              width: 32,
              height: 32,
              decoration: BoxDecoration(
                color: const Color(0xFFFFC107),
                borderRadius: BorderRadius.circular(10),
              ),
              child: const Icon(Icons.eco_rounded,
                  size: 18, color: Color(0xFF12251D)),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    L10n.get(
                        'AI Assistant', 'AI സഹായി', 'AI सहायक', 'AI உதவியாளர்'),
                    style: const TextStyle(
                        color: Colors.white,
                        fontSize: 16.5,
                        fontWeight: FontWeight.w800),
                  ),
                  if (farmDistrict.isNotEmpty || (planted?.isNotEmpty ?? false))
                    Text(
                      [
                        if (farmDistrict.isNotEmpty) farmDistrict,
                        if (planted != null && planted.isNotEmpty) planted,
                      ].join(' · '),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                          color: Color(0xFFCCF5E5),
                          fontSize: 11.5,
                          fontWeight: FontWeight.w500),
                    ),
                ],
              ),
            ),
          ],
        ),
        actions: [
          IconButton(
              tooltip: L10n.get('Talk', 'സംസാരിക്കാം'),
              icon: const Icon(Icons.graphic_eq_rounded),
              onPressed: _isLoading
                  ? null
                  : () {
                      if (!isListening && questionController.text.isNotEmpty) {
                        ScaffoldMessenger.of(context).showSnackBar(SnackBar(
                            content: Text(L10n.get(
                                'Send or clear your message first.',
                                'ആദ്യം സന്ദേശം അയയ്ക്കുകയോ മായ്ക്കുകയോ ചെയ്യൂ.'))));
                        return;
                      }
                      _resumeVoice();
                    }),
          IconButton(
              tooltip: 'Speak replies',
              icon: Icon(
                  _speak ? Icons.volume_up_rounded : Icons.volume_off_rounded,
                  color: Colors.white),
              onPressed: () {
                setState(() => _speak = !_speak);
                if (!_speak) {
                  _handsFree = false;
                  TTSService.stop();
                }
              }),
          IconButton(
              icon:
                  const Icon(Icons.delete_outline_rounded, color: Colors.white),
              tooltip: 'Clear chat',
              onPressed: () {
                _endVoice();
                questionController.clear();
                setState(() {
                  _generation++;
                  _isLoading = false;
                  _style = ReplyStyle.auto;
                  _lastEstimate = _brief != null;
                  _messages.clear();
                  final guide = widget.guide;
                  if (guide != null) {
                    _conversation =
                        _brief == null ? null : FarmConversation(_brief!);
                    _messages.add({
                      'isUser': false,
                      'text': '${guide.summary} ${guide.help}'
                    });
                    return;
                  }
                  final brief = _brief;
                  if (brief != null) {
                    _conversation = FarmConversation(brief);
                    _messages.add({'isUser': false, 'text': brief.intro});
                    return;
                  }
                  _welcome();
                });
              }),
        ],
      ),
      body: Column(
        children: [
          Container(
            margin: const EdgeInsets.fromLTRB(12, 10, 12, 6),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(16),
              border: Border.all(
                color: isListening
                    ? const Color(0xFF1B5E20)
                    : const Color(0xFFDCE9DF),
              ),
            ),
            child: Material(
              type: MaterialType.transparency,
              borderRadius: BorderRadius.circular(16),
              clipBehavior: Clip.antiAlias,
              child: SwitchListTile(
                dense: true,
                activeTrackColor: const Color(0xFF1B5E20),
                secondary: Container(
                  padding: const EdgeInsets.all(8),
                  decoration: BoxDecoration(
                    color: isListening
                        ? const Color(0xFFE8F5E9)
                        : const Color(0xFFF3F8F4),
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: Icon(
                    isListening
                        ? Icons.mic_rounded
                        : Icons.record_voice_over_outlined,
                    color: const Color(0xFF1B5E20),
                    size: 20,
                  ),
                ),
                title: Text(
                  isListening
                      ? L10n.get('Listening…', 'കേൾക്കുന്നു…')
                      : L10n.get('Hands-free conversation', 'സംസാരിക്കാം'),
                  style: const TextStyle(
                      fontWeight: FontWeight.w700,
                      fontSize: 13.5,
                      color: Color(0xFF12251D)),
                ),
                subtitle: Text(
                  L10n.get('Listen again after each spoken reply',
                      'ഓരോ മറുപടിക്കു ശേഷവും വീണ്ടും കേൾക്കും'),
                  style:
                      const TextStyle(fontSize: 11.5, color: Color(0xFF375244)),
                ),
                value: _handsFree,
                onChanged: (value) {
                  if (!value) {
                    _endVoice();
                    return;
                  }
                  if (TTSService.isMuted ||
                      _isLoading ||
                      questionController.text.isNotEmpty) {
                    ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
                        content: Text(
                            'Unmute audio and finish the current message first.')));
                    return;
                  }
                  setState(() {
                    _handsFree = true;
                    _speak = true;
                  });
                  startListening();
                },
              ),
            ),
          ),
          if (_handsFree)
            FilterChip(
                selected: _interruptible,
                avatar: const Icon(Icons.headphones, size: 18),
                label: Text(L10n.get(
                    'Interrupt · headphones', 'ഇടയ്ക്ക് പറയാം · ഹെഡ്ഫോൺ')),
                onSelected: (enabled) {
                  setState(() => _interruptible = enabled);
                  if (enabled && _talking && !isListening) {
                    startListening(duringReply: true);
                  }
                  if (!enabled && isListening && _talking) stopListening();
                }),
          if (isListening)
            const SizedBox(height: 30, child: Center(child: MicMeter())),
          // Quick action chips
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  if (widget.guide case final guide?) ...[
                    _quickChip(guide.t('Repeat', 'വീണ്ടും'), 'repeat'),
                    if (guide.items.length > 1)
                      _quickChip(
                          guide.t('Next crop', 'അടുത്ത വിള'), 'next crop'),
                  ],
                  if (_brief != null)
                    for (final prompt in [
                      if (_brief!.scenario != null) ...[
                        _brief!.t('Extra costs', 'അധിക ചെലവ്'),
                        _brief!.t('My budget', 'ബജറ്റ്'),
                        _brief!.t('Break even', 'മുതൽ കിട്ടാൻ')
                      ],
                      ..._brief!.prompts,
                      if (_brief!.scenario != null)
                        _brief!.t('Reset', 'ആദ്യം മുതൽ')
                    ])
                      _quickChip(prompt, prompt)
                  else if (widget.guide == null) ...[
                    _quickChip(
                      L10n.get('Weather', 'കാലാവസ്ഥ', 'मौसम', 'வானிலை'),
                      L10n.get(
                        'Will it rain tomorrow in ${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'my region'}?',
                        '${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'എന്റെ പ്രദേശത്ത്'} നാളെ മഴ ഉണ്ടാകുമോ?',
                        '${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'मेरे क्षेत्र'} में कल बारिश होगी क्या?',
                        '${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'என் பகுதியில்'} நாளை மழை பெய்யுமா?',
                      ),
                    ),
                    _quickChip(
                      L10n.get('Market', 'വിപണി', 'बाज़ार', 'சந்தை'),
                      L10n.get(
                        'What is the current mandi price for paddy in ${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'my farm area'}?',
                        '${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'എന്റെ പ്രദേശത്ത്'} ഇന്നത്തെ നെല്ലിന്റെ വിപണി വില എത്രയാണ്?',
                        '${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'मेरे क्षेत्र'} में आज धान का मंडी भाव क्या है?',
                        '${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'என் பகுதியில்'} இன்றைய நெல் சந்தை விலை என்ன?',
                      ),
                    ),
                    _quickChip(
                      L10n.get('Crop', 'വിള', 'फसल', 'பயிர்'),
                      L10n.get(
                        'What is the best crop to grow now in ${AppState.activeFarm.state.isNotEmpty ? AppState.activeFarm.state : 'my farm area'}?',
                        '${AppState.activeFarm.state.isNotEmpty ? AppState.activeFarm.state : 'എന്റെ പ്രദേശത്ത്'} ഇപ്പോൾ കൃഷി ചെയ്യാൻ പറ്റിയ വിള ഏതാണ്?',
                        '${AppState.activeFarm.state.isNotEmpty ? AppState.activeFarm.state : 'मेरे क्षेत्र'} में अभी उगाने के लिए सबसे अच्छी फसल कौन सी है?',
                        '${AppState.activeFarm.state.isNotEmpty ? AppState.activeFarm.state : 'என் பகுதியில்'} இப்போது பயிரிட சிறந்த பயிர் எது?',
                      ),
                    ),
                    _quickChip(
                      L10n.get('Soil', 'മണ്ണ്', 'मिट्टी', 'மண்'),
                      L10n.get(
                        'How do I improve soil health and reduce fertilizer costs?',
                        'മണ്ണിന്റെ ആരോഗ്യം എങ്ങനെ മെച്ചപ്പെടുത്താം, വളച്ചെലവ് കുറയ്ക്കാം?',
                        'मिट्टी की सेहत कैसे सुधारें और खाद का खर्च कैसे कम करें?',
                        'மண் வளத்தை மேம்படுத்தி உரச் செலவை குறைப்பது எப்படி?',
                      ),
                    ),
                    _quickChip(
                      L10n.get('Schemes', 'പദ്ധതി', 'योजना', 'திட்டம்'),
                      L10n.get(
                        'What government schemes am I eligible for as a farmer?',
                        'കർഷകന് ലഭിക്കാവുന്ന സർക്കാർ പദ്ധതികൾ ഏതൊക്കെയാണ്?',
                        'एक किसान के रूप में मैं किन सरकारी योजनाओं के लिए पात्र हूँ?',
                        'விவசாயியாக நான் தகுதியுள்ள அரசு திட்டங்கள் என்ன?',
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),

          // Chat messages
          Expanded(
            child: ListView.builder(
              controller: _scrollController,
              padding: const EdgeInsets.fromLTRB(12, 8, 12, 12),
              itemCount: _messages.length + (_isLoading ? 1 : 0),
              itemBuilder: (context, index) {
                if (_isLoading && index == _messages.length) {
                  return Row(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Container(
                        width: 30,
                        height: 30,
                        margin: const EdgeInsets.only(right: 8, bottom: 6),
                        decoration: BoxDecoration(
                          color: const Color(0xFF12251D),
                          borderRadius: BorderRadius.circular(10),
                        ),
                        child: const Icon(Icons.eco_rounded,
                            size: 16, color: Color(0xFFFFC107)),
                      ),
                      Container(
                        margin: const EdgeInsets.symmetric(vertical: 6),
                        padding: const EdgeInsets.symmetric(
                            horizontal: 14, vertical: 12),
                        decoration: BoxDecoration(
                          color: Colors.white,
                          borderRadius: BorderRadius.circular(16),
                          border: Border.all(color: const Color(0xFFD7E8DC)),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const SizedBox(
                              width: 16,
                              height: 16,
                              child: CircularProgressIndicator(
                                strokeWidth: 2,
                                color: Color(0xFF1B5E20),
                              ),
                            ),
                            const SizedBox(width: 10),
                            Text(
                              L10n.get('Thinking...', 'ചിന്തിക്കുന്നു...',
                                  'सोच रहा है...', 'யோசிக்கிறது...'),
                              style: TextStyle(
                                  color: Colors.grey.shade700, fontSize: 13.5),
                            ),
                          ],
                        ),
                      ),
                    ],
                  );
                }
                return _chatBubble(_messages[index]);
              },
            ),
          ),

          // Input area
          Container(
            padding: const EdgeInsets.fromLTRB(12, 10, 12, 12),
            decoration: BoxDecoration(
              color: Colors.white,
              border: const Border(top: BorderSide(color: Color(0xFFE0EDE4))),
              boxShadow: [
                BoxShadow(
                  color: Colors.black.withValues(alpha: 0.04),
                  blurRadius: 10,
                  offset: const Offset(0, -3),
                ),
              ],
            ),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    readOnly: isListening,
                    controller: questionController,
                    maxLines: 2,
                    minLines: 1,
                    style: const TextStyle(
                        color: Color(0xFF15291E), fontSize: 14.5),
                    textInputAction: TextInputAction.send,
                    onSubmitted: _sendQuestion,
                    decoration: InputDecoration(
                      hintText: L10n.get(
                        'Ask your farming question...',
                        'നിങ്ങളുടെ ചോദ്യം ചോദിക്കൂ...',
                        'अपना सवाल पूछें...',
                        'உங்கள் கேள்வி கேளுங்கள்...',
                      ),
                      hintStyle: const TextStyle(
                          color: Color(0xFF52665A), fontSize: 14),
                      prefixIcon: const Icon(Icons.chat_bubble_outline_rounded,
                          color: Color(0xFF1B5E20), size: 20),
                      filled: true,
                      fillColor: const Color(0xFFF5FAF6),
                      contentPadding: const EdgeInsets.symmetric(
                          horizontal: 16, vertical: 10),
                      border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(24),
                        borderSide: const BorderSide(color: Color(0xFFD2E4D7)),
                      ),
                      enabledBorder: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(24),
                        borderSide: const BorderSide(color: Color(0xFFD2E4D7)),
                      ),
                      focusedBorder: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(24),
                        borderSide: const BorderSide(
                            color: Color(0xFF1B5E20), width: 1.8),
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                CircleAvatar(
                  backgroundColor:
                      isListening ? Colors.red : const Color(0xFFE8F5E9),
                  child: IconButton(
                    icon: Icon(
                      isListening ? Icons.mic_off : Icons.mic_rounded,
                      color:
                          isListening ? Colors.white : const Color(0xFF1B5E20),
                    ),
                    onPressed: () async {
                      if (isListening) {
                        _endVoice(keepQuestion: true);
                      } else {
                        if (_isLoading) {
                          _generation++;
                          setState(() {
                            _isLoading = false;
                            _messages.last['failed'] = true;
                          });
                        }
                        _talking = false;
                        await startListening();
                      }
                    },
                  ),
                ),
                const SizedBox(width: 6),
                CircleAvatar(
                  backgroundColor: const Color(0xFF12251D),
                  child: IconButton(
                    icon: const Icon(Icons.send, color: Colors.white),
                    onPressed: _isLoading
                        ? null
                        : () => _sendQuestion(questionController.text),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
