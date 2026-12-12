import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import '../../core/theme/ithute_theme.dart';
import '../../research_bloc.dart';
import '../../registration.dart';
import '../dashboard/dashboard_page.dart';
import 'survey_panel.dart';
import 'hero_panel.dart';

class ResearchPage extends StatefulWidget {
  const ResearchPage({super.key});
  @override
  State<ResearchPage> createState() => _ResearchPageState();
}

class _ResearchPageState extends State<ResearchPage> {
  bool admin = Uri.base.queryParameters['view'] == 'admin';
  final surveyScroll = ScrollController();
  @override
  void dispose() {
    surveyScroll.dispose();
    super.dispose();
  }

  @override
  void initState() {
    super.initState();
    if (admin) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) context.read<DashboardCubit>().refresh();
      });
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      titleSpacing: 16,
      flexibleSpace: const DecoratedBox(
        decoration: BoxDecoration(
          gradient: LinearGradient(colors: [ink, Color(0xff12665e)]),
        ),
      ),
      title: const Row(
        children: [
          Icon(Icons.school_rounded, color: Color(0xffb9f4e1)),
          SizedBox(width: 10),
          Flexible(
            child: Text(
              'Ithute School',
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                fontWeight: FontWeight.w800,
                color: Colors.white,
              ),
            ),
          ),
        ],
      ),
      actions: [
        if (!admin)
          TextButton(
            onPressed: () => Navigator.of(
              context,
            ).push(MaterialPageRoute(builder: (_) => const RegistrationPage())),
            child: const Text('Apply', style: TextStyle(color: Colors.white)),
          ),
        TextButton.icon(
          style: TextButton.styleFrom(
            foregroundColor: Colors.white,
            backgroundColor: Colors.white12,
          ),
          onPressed: () {
            setState(() => admin = !admin);
            if (admin) context.read<DashboardCubit>().refresh();
          },
          icon: Icon(admin ? Icons.arrow_back : Icons.lock_outline, size: 18),
          label: Text(admin ? 'Survey' : 'Admin'),
        ),
        const SizedBox(width: 8),
      ],
    ),
    body: admin
        ? const SafeArea(child: Dashboard())
        : BlocListener<ResearchBloc, ResearchState>(
            listenWhen: (previous, current) =>
                previous.step != current.step ||
                (previous.status != current.status &&
                    current.status == ResearchStatus.success),
            listener: (context, state) {
              if (surveyScroll.hasClients) surveyScroll.jumpTo(0);
            },
            child: SafeArea(
              child: LayoutBuilder(
                builder: (context, constraints) {
                  final wide = constraints.maxWidth >= 1000;
                  final motion = MediaQuery.disableAnimationsOf(context)
                      ? Duration.zero
                      : const Duration(milliseconds: 300);
                  return SingleChildScrollView(
                    controller: surveyScroll,
                    padding: EdgeInsets.symmetric(
                      horizontal: constraints.maxWidth < 480 ? 14 : 28,
                      vertical: 24,
                    ),
                    child: Center(
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 1240),
                        child: AnimatedSwitcher(
                          duration: motion,
                          child: BlocBuilder<ResearchBloc, ResearchState>(
                            key: const ValueKey('survey'),
                            builder: (context, state) {
                              final form = SurveyPanel(state: state);
                              if (state.step != 0 ||
                                  state.status == ResearchStatus.success) {
                                return Center(
                                  child: ConstrainedBox(
                                    constraints: const BoxConstraints(
                                      maxWidth: 760,
                                    ),
                                    child: form,
                                  ),
                                );
                              }
                              return wide
                                  ? Row(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                        const Expanded(
                                          flex: 4,
                                          child: HeroPanel(),
                                        ),
                                        const SizedBox(width: 28),
                                        Expanded(flex: 6, child: form),
                                      ],
                                    )
                                  : Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.stretch,
                                      children: [
                                        const HeroPanel(),
                                        const SizedBox(height: 20),
                                        form,
                                      ],
                                    );
                            },
                          ),
                        ),
                      ),
                    ),
                  );
                },
              ),
            ),
          ),
  );
}
