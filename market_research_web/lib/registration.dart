import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:url_launcher/url_launcher.dart';
import 'research_bloc.dart';
import 'core/theme/ithute_theme.dart';
import 'features/registration/registration_widgets.dart';
import 'shared/widgets/panel.dart';
import 'shared/widgets/tutor_brand.dart';

import 'features/registration/registration_bloc.dart';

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
  late final RegistrationBloc bloc = RegistrationBloc(context.read<ResearchRepository>())
    ..add(const IntakesRequested());

  @override
  void dispose() {
    bloc.close();
    first.dispose();
    last.dispose();
    phone.dispose();
    super.dispose();
  }

  void submit() {
    if (form.currentState?.validate() == true)
      bloc.add(RegistrationSubmitted(first.text, last.text, phone.text));
  }

  @override
  Widget build(BuildContext context) => BlocConsumer<RegistrationBloc, RegistrationState>(
      bloc: bloc,
      listenWhen: (_, next) => next.returning,
      listener: (context, _) {
        if (Navigator.canPop(context)) {
          Navigator.pop(context);
        } else {
          launchUrl(Uri.base.resolve('/research/'), webOnlyWindowName: '_self');
        }
      },
      builder: (context, state) {
        final RegistrationState(
          :intakes,
          :selected,
          :loading,
          :sending,
          :adult,
          :consent,
          :error,
          :reference
        ) = state;
        return Scaffold(
          appBar: AppBar(
            title: const TutorBrand(),
            flexibleSpace: const DecoratedBox(
              decoration: BoxDecoration(
                gradient: LinearGradient(colors: [ink, Color(0xff12665e)]),
              ),
            ),
            actions: [
              TextButton(
                onPressed: sending ? null : () => bloc.add(const ReturnToSurvey()),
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
                        message: 'Application received. This is not an admission offer.',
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
                          onSelected: loading ? null : () => bloc.add(IntakeSelected(item)),
                        ),
                      const SizedBox(height: 16),
                      OutlinedButton.icon(
                        onPressed: loading ? null : () => bloc.add(const IntakesRequested()),
                        icon: const Icon(Icons.refresh),
                        label: const Text('Refresh available intakes'),
                      ),
                    ] else
                      RegistrationDetailsForm(
                        formKey: form,
                        intake: selected,
                        first: first,
                        last: last,
                        phone: phone,
                        adult: adult,
                        consent: consent,
                        sending: sending,
                        onAdult: (value) => bloc.add(AgreementChanged(adult: value)),
                        onConsent: (value) => bloc.add(AgreementChanged(consent: value)),
                        onSubmit: submit,
                        onBack: () => bloc.add(const IntakeSelected(null)),
                      ),
                    if (error != null) ...[
                      const SizedBox(height: 16),
                      IthutePanel(
                        child: Semantics(
                          liveRegion: true,
                          child: Text(
                            error,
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
      });
}
