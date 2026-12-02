// Delivery pipeline (after merge to main, and nightly). GitHub Actions protects main; Jenkins ships it.
// A failure stops the pipeline and nothing is deployed. Rollback: kubectl rollout undo.
// Jenkins runs in a container with Docker and a kubeconfig stored as a Jenkins credential (never in git).
// A GitHub webhook cannot reach Jenkins on a laptop: use SCM polling (below) or a tunnel such as ngrok.
pipeline {
  agent any
  triggers { pollSCM('H/2 * * * *'); cron('H 2 * * *') }
  environment {
    TAG = "${env.GIT_COMMIT.take(7)}"
    REGISTRY = "localhost:5001"          // kind local registry; change for yours
    NS = "idea-validator"
  }
  stages {
    stage('Build') { steps { sh 'REGISTRY=$REGISTRY TAG=$TAG ./scripts/build_images.sh' } }
    stage('Push')  { steps { sh 'REGISTRY=$REGISTRY TAG=$TAG ./scripts/push_images.sh' } }
    stage('Deploy') { steps { withCredentials([file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG')]) {
      sh 'REGISTRY=$REGISTRY TAG=$TAG NS=$NS ./scripts/deploy.sh' } } }
    stage('Smoke') { steps { withCredentials([file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG')]) {
      sh 'NS=$NS ./scripts/smoke_test.sh' } } }
    stage('Eval (nightly)') {
      when { triggeredBy 'TimerTrigger' }
      steps { withCredentials([file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG')]) {
        sh 'NS=$NS ./scripts/run_eval_job.sh' } }
    }
  }
  post { failure { echo 'Pipeline failed, nothing promoted. Roll back with: kubectl rollout undo deploy/<name> -n idea-validator' } }
}
