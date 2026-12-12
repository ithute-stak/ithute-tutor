import 'dart:convert';
import 'dart:math';
import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:url_launcher/url_launcher.dart';
import 'research_bloc.dart';
import 'core/theme/ithute_theme.dart';
import 'features/registration/registration_widgets.dart';
import 'shared/widgets/panel.dart';
import 'shared/widgets/tutor_brand.dart';

String registrationKey() {
  final random = Random.secure();
  final bytes = List.generate(16, (_) => random.nextInt(256));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  final hex = bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  return '${hex.substring(0, 8)}-${hex.substring(8, 12)}-${hex.substring(12, 16)}-${hex.substring(16, 20)}-${hex.substring(20)}';
}

class RegistrationPage extends StatefulWidget {
  const RegistrationPage({super.key});
  @override
  State<RegistrationPage> createState() => _RegistrationPageState();
}

class _RegistrationPageState extends State<RegistrationPage> {
  final form = GlobalKey<FormState>();
  final first = TextEditingController(),
      last = TextEditingController(),
      phone = TextEditingController();
  List<dynamic> intakes = [];
  Map? selected;
  bool loading = true, sending = false, adult = false, consent = false;
  String? error, reference, key, previousBody;
  @override
  void initState() {
    super.initState();
    load();
  }

  @override
  void dispose() {
    first.dispose();
    last.dispose();
    phone.dispose();
    super.dispose();
  }

  Future<void> load() async {
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final data = await context.read<ResearchRepository>().get(
        'registration/intakes',
      );
      if (mounted) setState(() => intakes = data['items'] as List);
    } catch (_) {
      if (mounted)
        setState(
          () => error = 'Could not load available intakes. Please try again.',
        );
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> submit() async {
    if (sending || !form.currentState!.validate() || !adult || !consent) return;
    final body = jsonEncode({
      'intake_id': selected!['id'],
      'first_name': first.text.trim(),
      'last_name': last.text.trim(),
      'phone': phone.text.trim(),
      'adult': adult,
      'consent': consent,
    });
    if (previousBody != body || key == null) {
      key = registrationKey();
      previousBody = body;
    }
    setState(() {
      sending = true;
      error = null;
    });
    try {
      final repo = context.read<ResearchRepository>();
      final r = await repo.client
          .post(
            repo.endpoint('registration/applications'),
            headers: {
              'Content-Type': 'application/json',
              'Idempotency-Key': key!,
            },
            body: body,
          )
          .timeout(const Duration(seconds: 20));
      if (r.statusCode != 201) throw ResearchFailure(r.statusCode);
      final data = jsonDecode(r.body) as Map;
      if (mounted) setState(() => reference = data['reference'] as String);
    } catch (_) {
      if (mounted)
        setState(
          () => error =
              'Application not confirmed. Retry with the same details, or check whether the intake is still open.',
        );
    } finally {
      if (mounted) setState(() => sending = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: const TutorBrand(),
      flexibleSpace: const DecoratedBox(
        decoration: BoxDecoration(
          gradient: LinearGradient(colors: [ink, Color(0xff12665e)]),
        ),
      ),
      actions: [
        TextButton(
          onPressed: sending
              ? null
              : () => launchUrl(
                  Uri.base.resolve('/research/'),
                  webOnlyWindowName: '_self',
                ),
          child: const Text('Survey', style: TextStyle(color: Colors.white)),
        ),
        const SizedBox(width: 8),
      ],
    ),
    body: SafeArea(
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 820),
          child: ListView(
            padding: EdgeInsets.all(
              MediaQuery.sizeOf(context).width < 480 ? 14 : 28,
            ),
            children: [
              RegistrationHeader(
                step: reference != null
                    ? 2
                    : selected == null
                    ? 0
                    : 1,
              ),
              const SizedBox(height: 20),
              if (reference != null)
                RegistrationMessage(
                  icon: Icons.check_circle_outline,
                  title: 'Application received',
                  message:
                      'Application received. This is not an admission offer.',
                  reference: reference,
                )
              else if (selected == null) ...[
                const Text(
                  'Available intakes',
                  style: TextStyle(
                    color: ink,
                    fontSize: 22,
                    fontWeight: FontWeight.w800,
                  ),
                ),
                const SizedBox(height: 6),
                const Text(
                  'Choose an available intake to apply. This is separate from our research questionnaire.',
                  style: TextStyle(color: muted, height: 1.4),
                ),
                const SizedBox(height: 16),
                if (loading) const LinearProgressIndicator(),
                if (!loading && error == null && intakes.isEmpty)
                  const RegistrationMessage(
                    icon: Icons.event_available_outlined,
                    title: 'No open intakes',
                    message:
                        'Applications are not open at the moment. Please check again later.',
                  ),
                for (final item in intakes)
                  IntakeOption(
                    intake: item as Map,
                    onSelected: loading
                        ? null
                        : () => setState(() {
                            selected = item;
                            error = null;
                          }),
                  ),
                const SizedBox(height: 16),
                OutlinedButton.icon(
                  onPressed: loading ? null : load,
                  icon: const Icon(Icons.refresh),
                  label: const Text('Refresh available intakes'),
                ),
              ] else
                RegistrationDetailsForm(
                  formKey: form,
                  intake: selected!,
                  first: first,
                  last: last,
                  phone: phone,
                  adult: adult,
                  consent: consent,
                  sending: sending,
                  onAdult: (value) => setState(() => adult = value),
                  onConsent: (value) => setState(() => consent = value),
                  onSubmit: submit,
                  onBack: () => setState(() {
                    selected = null;
                    error = null;
                  }),
                ),
              if (error != null) ...[
                const SizedBox(height: 16),
                IthutePanel(
                  child: Semantics(
                    liveRegion: true,
                    child: Text(
                      error!,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    ),
  );
}
