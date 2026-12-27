import angular from "angular";

// Value provided by the server when the commit hash is not known.
const DEVELOPMENT_VERSION = "development";

function controller($scope, $http) {

  function initialize() {
    $http.get("./api/v1/status").then(({data}) => {
      const commit = data.services.frontend.commit;
      $scope.commit = commit;
      $scope.hasCommitLink = commit !== DEVELOPMENT_VERSION;
    });
  }

  angular.element(initialize);
}

controller.$inject = ["$scope", "$http"];

let initialized = false;

export default function register(app) {
  if (initialized) {
    return;
  }
  initialized = true;
  app.controller("view-about", controller);
}
