import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../core/layout/admin_sidebar.dart';
import '../../core/layout/portal_bar.dart';
import '../dashboard/dashboard_bloc.dart';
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
  final scaffold = GlobalKey<ScaffoldState>();
  final surveyScroll = ScrollController();
  @override
  void dispose() {
    surveyScroll.dispose();
    super.dispose();
  }

  Future<void> navigate(BuildContext context, DashboardState state) async {
    final action = state.destination!;
    if (action == Destination.drawer) {
      scaffold.currentState?.openDrawer();
      return;
    }
    if (action == Destination.registration) {
      await Navigator.of(context)
          .push(MaterialPageRoute(builder: (_) => const RegistrationPage()));
      return;
    }
    final account = action == Destination.account;
    final path = account
        ? '/research/admin.html'
        : '/api/market-research/reports/${action.name}${state.filterQuery}';
    try {
      if (await launchUrl(Uri.base.resolve(path),
          webOnlyWindowName: account ? '_self' : '_blank')) return;
    } catch (_) {}
    if (context.mounted)
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(
              account ? 'Could not open your account.' : 'Could not open report download.')));
  }

  @override
  Widget build(BuildContext context) => BlocConsumer<DashboardBloc, DashboardState>(
      listenWhen: (_, state) => state.destination != null,
      listener: navigate,
      builder: (context, state) => Scaffold(
            key: scaffold,
            appBar: PortalBar(state: state),
            drawer: state.admin && MediaQuery.sizeOf(context).width < desktopWidth
                ? const Drawer(child: SafeArea(child: AdminSidebar(drawer: true)))
                : null,
            body: state.admin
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
                                              crossAxisAlignment: CrossAxisAlignment.start,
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
                                              crossAxisAlignment: CrossAxisAlignment.stretch,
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
          ));
}
